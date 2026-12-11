using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;

namespace MartinBridge.Http
{
    // No Unity dependency. One short lock protects bounded records/queue and immutable JSON.
    public sealed class HttpCommandStore
    {
        private sealed class Record
        {
            public string Id, Command, Created, Updated;
            public string Status = "queued", Invocation = "not_called";
            public string Current, Highest, Reason, Verdict, TerminalReason;
            public int? ModeBefore, ModeAfter;
            public string ModeEffect;
            public PendingCommand Pending;
            public double Finished;
            public bool Terminal => Verdict != null;
        }
        private const double TerminalTtlSeconds = 60;
        private static readonly HashSet<string> AllowedCommands = new HashSet<string>
        {
            "follow_player", "gather_wood", "gather_stone", "repair_restock",
            "set_combat_mode_melee", "set_combat_mode_balanced", "set_combat_mode_ranged",
            "toggle_gather_ore", "toggle_forage", "toggle_smelt", "toggle_hunt",
            "toggle_farm", "toggle_fish", "toggle_cook"
        };
        private readonly object _sync = new object();
        private readonly Queue<PendingCommand> _queue = new Queue<PendingCommand>();
        private readonly Dictionary<string, Record> _records = new Dictionary<string, Record>();
        private readonly Dictionary<string, Record> _idem = new Dictionary<string, Record>();
        private readonly Func<double> _clock;
        private readonly Func<DateTime> _utc;
        private readonly int _capacity;
        private readonly string _prefix = Guid.NewGuid().ToString("N").Substring(0, 12);
        private long _sequence;
        private bool _stopped;
        private SessionStamp _session = new SessionStamp(0, 0, false);
        private bool _snapshotKnown;
        private double _published = double.NegativeInfinity;
        private string _state = "{\"api_version\":\"1\",\"observed_at_utc\":null,\"game_session\":\"none\",\"session_epoch\":0,\"world_uid\":null,\"binding\":{\"status\":\"unbound\",\"reason\":\"no_snapshot\",\"companion_id\":null},\"player\":null,\"companion\":null}";
        public HttpCommandStore(int capacity = 16, Func<double> clock = null, Func<DateTime> utc = null)
        {
            if (capacity < 1 || capacity > 16) throw new ArgumentOutOfRangeException(nameof(capacity));
            _capacity = capacity; _clock = clock ?? (() => (double)Stopwatch.GetTimestamp() / Stopwatch.Frequency); _utc = utc ?? (() => DateTime.UtcNow);
        }
        private string Now() => _utc().ToUniversalTime().ToString("o", CultureInfo.InvariantCulture);
        public void Publish(SessionStamp session, string stateJson, bool snapshotKnown = true)
        {
            lock (_sync)
            {
                if (!_session.Same(session))
                {
                    foreach (Record r in _records.Values)
                        if (!r.Terminal) Finish(r, r.Pending.Session.Active ? "aborted" : "refused", r.Pending.Session.Active ? (session.Active ? "world_changed" : "session_lost") : "session_unavailable");
                    _queue.Clear(); _idem.Clear();
                }
                _session = session; _state = stateJson; _snapshotKnown = snapshotKnown; _published = _clock();
            }
        }
        public ApiReply Health(string version)
        {
            lock (_sync) return new ApiReply(200, JsonCodec.Encode(JsonCodec.Map("api_version", "1", "bridge_version", version,
                // S28-2: the four legacy ids cancel on repeat (S2.8). Pre-S2.8 Bridges
                // do not advertise this contract; clients must fail closed before POST.
                "legacy_toggle_contract", "repeat_cancel_v1",
                "transport", _stopped ? "stopped" : "ready", "game_session", _session.Active ? "active" : "none",
                "session_epoch", _session.Epoch, "world_uid", _session.Active ? _session.World.ToString(CultureInfo.InvariantCulture) : null,
                // Explicit capability: the build emits companion.perception in this contract.
                "perception_contract", PerceptionValues.Contract)));
        }
        public ApiReply State()
        {
            lock (_sync)
            {
                bool stale = !_snapshotKnown || !_session.Active || _clock() - _published > 2;
                return new ApiReply(200, "{\"stale\":" + (stale ? "true," : "false,") + _state.Substring(1));
            }
        }
        public ApiReply Enqueue(string command, string requestId)
        {
            lock (_sync)
            {
                Prune();
                if (_stopped) return ApiReply.Error(503, "transport_unavailable");
                if (requestId != null && _idem.TryGetValue(requestId, out Record previous))
                {
                    if (previous.Command != command) return ApiReply.Error(409, "idempotency_conflict");
                    return new ApiReply(202, Serialize(previous));
                }
                if (!AllowedCommands.Contains(command)) return ApiReply.Error(400, "invalid_command");
                if (_queue.Count >= _capacity || requestId != null && _idem.Count >= 128) return ApiReply.Error(503, "queue_full");
                if (_records.Count >= 128)
                {
                    string oldest = null; double time = double.MaxValue;
                    foreach (var pair in _records) if (pair.Value.Terminal && pair.Value.Finished < time) { time = pair.Value.Finished; oldest = pair.Key; }
                    if (oldest == null) return ApiReply.Error(503, "history_full");
                    _records.Remove(oldest);
                }
                string id = _prefix + "-" + (++_sequence).ToString(CultureInfo.InvariantCulture);
                // Stale publication cannot authorize a command arriving while the main thread is paused.
                var stamp = new SessionStamp(_session.Epoch, _session.World, _session.Active && _snapshotKnown && _clock() - _published <= 2);
                var pending = new PendingCommand(id, command, stamp, _clock());
                var record = new Record { Id = id, Command = command, Created = Now(), Updated = Now(), Pending = pending };
                _records.Add(id, record); _queue.Enqueue(pending);
                if (requestId != null) _idem.Add(requestId, record);
                return new ApiReply(202, Serialize(record));
            }
        }
        public ApiReply Get(string id)
        {
            lock (_sync) { Prune(); return _records.TryGetValue(id, out Record r) ? new ApiReply(200, Serialize(r)) : ApiReply.Error(404, "command_not_found"); }
        }
        public bool TryTake(SessionStamp current, out PendingCommand pending)
        {
            lock (_sync)
            {
                Prune(); pending = null;
                if (_stopped || _queue.Count == 0) return false;
                PendingCommand p = _queue.Dequeue();
                if (!_records.TryGetValue(p.Id, out Record r) || r.Terminal) return true;
                if (!p.Session.Active) Finish(r, "refused", "session_unavailable");
                else if (_clock() - p.Enqueued > 2) Finish(r, "refused", "queue_expired");
                else if (!p.Session.Same(current)) Finish(r, "aborted", current.Active ? "world_changed" : "session_lost");
                else pending = p;
                return true;
            }
        }
        public void Called(string id)
        {
            if (id == null) return;
            lock (_sync) if (_records.TryGetValue(id, out Record r) && !r.Terminal) { r.Invocation = "called"; r.Status = "observing"; r.Updated = Now(); }
        }
        public void Refuse(string id, string reason)
        {
            if (id == null) return;
            lock (_sync) if (_records.TryGetValue(id, out Record r) && !r.Terminal) Finish(r, "refused", reason);
        }
        public void Observe(string id, string current, string highest, string reason)
        {
            if (id == null) return;
            lock (_sync) if (_records.TryGetValue(id, out Record r) && !r.Terminal)
            { r.Current = current; r.Highest = highest; r.Reason = reason; r.Updated = Now(); }
        }
        /// <summary>
        /// Facts of a work-mode toggle application (mode_before/mode_after decided on the
        /// main thread by the standard menu procedure). mode_effect tells activation
        /// from cancellation: mode_after == 0 cancels. follow_player never calls this
        /// and keeps all three fields null; wood/stone/repair joined the toggles (S2.8).
        /// </summary>
        public void SetModeFacts(string id, int modeBefore, int modeAfter)
        {
            if (id == null) return;
            lock (_sync) if (_records.TryGetValue(id, out Record r) && !r.Terminal)
            {
                r.ModeBefore = modeBefore; r.ModeAfter = modeAfter;
                r.ModeEffect = modeAfter == 0 ? "cancelled" : "activated";
                r.Updated = Now();
            }
        }
        public void Complete(string id, string verdict, string reason)
        {
            if (id == null) return;
            lock (_sync) if (_records.TryGetValue(id, out Record r) && !r.Terminal) Finish(r, verdict, reason);
        }
        public void Stop()
        {
            lock (_sync) { _stopped = true; foreach (Record r in _records.Values) if (!r.Terminal) Finish(r, "aborted", "transport_stopped"); _queue.Clear(); }
        }
        private void Finish(Record r, string verdict, string reason)
        {
            r.Verdict = verdict; r.TerminalReason = reason; r.Status = verdict == "not_confirmed" ? "completed" : verdict;
            r.Updated = Now(); r.Finished = _clock();
        }
        private void Prune()
        {
            double now = _clock();
            PruneTerminal(_records, now);
            // History eviction may have removed a record still protected by UUID dedup.
            // Scan independently; active commands and unexpired UUIDs are never evicted.
            PruneTerminal(_idem, now);
        }
        private static void PruneTerminal(Dictionary<string, Record> records, double now)
        {
            var remove = new List<string>();
            foreach (var pair in records)
                if (pair.Value.Terminal && now - pair.Value.Finished >= TerminalTtlSeconds) remove.Add(pair.Key);
            foreach (string id in remove) records.Remove(id);
        }
        private static string Serialize(Record r) => JsonCodec.Encode(JsonCodec.Map(
            "api_version", "1", "command_id", r.Id, "command", r.Command, "status", r.Status,
            "session_epoch_at_enqueue", r.Pending.Session.Epoch, "session_epoch", r.Pending.Session.Epoch,
            "accepted_at_utc", r.Created, "created_at_utc", r.Created, "updated_at_utc", r.Updated,
            "status_url", "/v1/commands/" + r.Id, "invocation", r.Invocation,
            "mode_before", r.ModeBefore, "mode_after", r.ModeAfter, "mode_effect", r.ModeEffect,
            "observation", r.Current == null ? null : JsonCodec.Map("current", r.Current, "highest", r.Highest, "reason", r.Reason),
            "terminal", r.Terminal ? JsonCodec.Map("verdict", r.Verdict, "reason", r.TerminalReason) : null,
            "execution_verified", false));
    }
}
