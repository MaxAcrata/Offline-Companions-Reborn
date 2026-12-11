using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using BepInEx.Configuration;
using Companions;
using MartinBridge.Http;
using UnityEngine;

namespace MartinBridge
{
    public partial class MartinBridgePlugin
    {
        private HttpCommandStore _httpStore;
        private HttpTransport _httpTransport;
        private string _activeHttpId;
        private float _publishAt;
        private int _httpPlayerInstance;
        private bool _httpPlayerSeen;

        private void InitializeHttp()
        {
            // This method is called once on Unity's main thread. Never reload cfg from workers.
            try
            {
                var options = new HttpOptions
                {
                    Enabled = Config.Bind("Http", "HttpEnabled", false, "Opt-in local API; requires a 64-hex random secret.").Value,
                    Host = Config.Bind("Http", "HttpHost", "127.0.0.1", "Only 127.0.0.1 is accepted.").Value,
                    Port = Config.Bind("Http", "HttpPort", 8765, "Local API port, 1024..65535.").Value,
                    Token = Config.Bind("Http", "HttpToken", "", "Local secret: generate 32 random bytes, encode as 64 hex characters. Never share this cfg.").Value,
                    QueueCapacity = Config.Bind("Http", "HttpQueueCapacity", 16, "Maximum pending commands, 1..16.").Value,
                    BodyMaxBytes = Config.Bind("Http", "HttpBodyMaxBytes", 4096, "Maximum JSON body bytes, 1..4096.").Value
                };
                if (!options.Enabled) { Logger.LogInfo("HTTP disabled (default)."); return; }
                if (!options.Valid) { Logger.LogWarning("HTTP disabled: invalid configuration (check loopback, port, limits and secret format)."); return; }
                _httpStore = new HttpCommandStore(options.QueueCapacity);
                PublishHttpState();
                _httpTransport = new HttpTransport(options, _httpStore, PluginVersion);
                if (!_httpTransport.Start(out string diagnostic)) { _httpTransport.Dispose(); _httpTransport = null; _httpStore.Stop(); Logger.LogWarning(diagnostic); }
                else Logger.LogInfo("HTTP ready on loopback; protect the local cfg with your Windows user ACL. Secret is never logged.");
            }
            catch (Exception) { _httpTransport?.Dispose(); _httpTransport = null; _httpStore?.Stop(); Logger.LogWarning("HTTP disabled: initialization failed."); }
        }
        private SessionStamp CurrentHttpSession() => new SessionStamp(_core.SessionEpoch, _core.WorldUid, _core.InSession);
        private void StopHttp()
        {
            _httpStore?.Stop(); _httpTransport?.Dispose(); _httpTransport = null;
        }
        private void TickHttp()
        {
            if (_httpStore == null || _httpTransport == null) return;
            if (Time.unscaledTime >= _publishAt)
            {
                _publishAt = Time.unscaledTime + 0.25f;
                try { PublishHttpState(); } catch (Exception) { PublishHttpUnavailable(); }
            }
            var budget = Stopwatch.StartNew();
            for (int i = 0; i < 4 && budget.Elapsed.TotalMilliseconds < 1; i++)
            {
                if (!_httpStore.TryTake(CurrentHttpSession(), out PendingCommand pending)) break;
                if (pending == null) continue;
                try
                {
                    string reason;
                    if (pending.Command == "follow_player")
                    {
                        reason = StartFollowTest(pending.Id);
                    }
                    else if (StanceCommands.IsStance(pending.Command))
                    {
                        reason = StartStanceCommand(pending.Id, pending.Command);
                    }
                    else
                    {
                        reason = StartWorkModeCommand(pending.Id, pending.Command);
                    }
                    if (reason != null) _httpStore.Refuse(pending.Id, reason);
                }
                catch (Exception e) when (e is MissingMethodException || e is TypeLoadException)
                { _httpStore.Refuse(pending.Id, "internal_error"); throw; }
                catch (Exception)
                {
                    _httpStore.Refuse(pending.Id, "internal_error");
                    if (_activeHttpId == pending.Id) _core.AbortActive("HTTP dispatch error", out _);
                }
            }
        }
        private void PublishHttpUnavailable()
        {
            SessionStamp stamp = CurrentHttpSession();
            _httpStore.Publish(stamp, StateEnvelope.Unavailable(stamp), false);
        }
        private void PublishHttpState()
        {
            if (_httpStore == null) return;
            SessionStamp stamp = CurrentHttpSession();
            BindResult bind = MartinBinder.Evaluate(StateProbe.CachedCandidates(), _core.BoundId, _expectedName.Value, LocalOwnerId(), _core.BoundId.Length == 0 && !_core.EverBound);
            // One timestamp for every block: companion state and perception share the
            // same main-thread cycle (A15 contract), so the consumer never mixes ages.
            string observedAt = DateTime.UtcNow.ToString("o", CultureInfo.InvariantCulture);
            object player = CapturePlayer(stamp);
            object companion = null;
            if (stamp.Active && _core.BoundId.Length > 0 && bind.State == BindState.Bound)
            {
                List<CompanionSetup> matches = StateProbe.FindByIdInCache(_core.BoundId);
                CompanionSetup setup = matches.Count == 1 ? matches[0] : null;
                Candidate fresh = StateProbe.BuildCandidate(setup, Player.m_localPlayer != null ? Player.m_localPlayer.transform : null);
                if (setup != null && fresh.CompanionId == _core.BoundId && fresh.IsValid && fresh.IsAlive && OwnerOk(fresh.Owner, LocalOwnerId()) && Player.m_localPlayer != null)
                {
                    Character ch = setup.GetComponent<Character>();
                    Vector3 p = setup.transform.position;
                    int mode = setup.GetComponent<ZNetView>().GetZDO().GetInt("HC_ActionMode".GetStableHashCode(), StateProbe.ModeUnknown);
                    Dictionary<string, object> perception = PerceptionProbe.Capture(setup, _core.BoundId,
                        stamp.Active ? stamp.World.ToString(CultureInfo.InvariantCulture) : null, stamp.Epoch, observedAt);
                    companion = StateEnvelope.Companion(fresh.Name, true, ch.GetHealth(), ch.GetMaxHealth(),
                        p.x, p.y, p.z, mode == StateProbe.ModeUnknown ? (int?)null : mode,
                        mode == StateProbe.ModeUnknown ? null : ModeNames.Describe(mode), fresh.DistanceToPlayer,
                        BiomeProbe.ForCompanion(CompanionCacheKey(setup), p), perception);
                }
                else bind = new BindResult { State = !OwnerOk(fresh.Owner, LocalOwnerId()) ? BindState.OwnerMismatch : BindState.InstanceInvalid };
            }
            string status = !stamp.Active || _core.BoundId.Length == 0 && bind.State == BindState.Bound ? "unbound" : BindingCode(bind.State);
            _httpStore.Publish(stamp, StateEnvelope.Snapshot(stamp, observedAt, status, status == "bound" ? null : status,
                _core.BoundId.Length > 0 ? _core.BoundId : null, player, companion));
        }

        /// <summary>
        /// Local player's own health and biome. Never the companion's, never another
        /// player's: Player.m_localPlayer is the local entity only, and null is
        /// published (UNKNOWN) when the session or the entity is unavailable.
        /// </summary>
        private static object CapturePlayer(SessionStamp stamp)
        {
            if (!stamp.Active) return null;
            Player local = Player.m_localPlayer;
            if (local == null) return null;
            Character character = local as Character;
            if (character == null) return null;
            Vector3 p = local.transform.position;
            return StateEnvelope.Player(character.GetHealth(), character.GetMaxHealth(), BiomeProbe.ForPlayer(p));
        }
        /// <summary>
        /// Biome cache identity for the bound companion: bound id plus the live
        /// instance, so neither a new binding nor a replaced instance can inherit
        /// the previous entity's biome sample.
        /// </summary>
        private string CompanionCacheKey(CompanionSetup setup)
        {
            try { return _core.BoundId + ":" + setup.GetInstanceID().ToString(CultureInfo.InvariantCulture); }
            catch (Exception) { return _core.BoundId + ":unknown"; }
        }
        private static string BindingCode(BindState state)
        {
            switch (state)
            {
                case BindState.Bound: return "bound";
                case BindState.InstanceUnloaded: return "instance_unloaded";
                case BindState.OwnerMismatch: return "owner_mismatch";
                case BindState.DuplicateId: case BindState.Ambiguous: return "duplicate_id";
                case BindState.NotLoaded: case BindState.AwaitingExplicitBind: case BindState.NameMatchWithoutId: return "unbound";
                default: return "invalid";
            }
        }
        private static string ObservationCode(FollowStatus status)
        {
            switch (status)
            {
                case FollowStatus.FollowTargetSet: return "follow_target_set";
                case FollowStatus.MovementObserved: return "movement_observed";
                case FollowStatus.ApproachObserved: return "approach_observed";
                default: return "indeterminate";
            }
        }
        private void OnCoreAbort(string detail)
        {
            // Existing local A-0 diagnostics remain; API never exports this free-form text.
            string head = detail.Split(new[] { "Last observation:" }, StringSplitOptions.None)[0];
            string reason = head.Contains("superseded") ? "superseded" : head.Contains("session lost") ? "session_lost" : head.Contains("world changed") ? "world_changed"
                : head.Contains("player") ? "player_unavailable" : head.Contains("owner") ? "owner_mismatch" : head.Contains("ambiguity") ? "duplicate_id"
                : head.Contains("reset") ? "binding_reset" : head.Contains("instance") || head.Contains("companion") ? "npc_instance_replaced" : "internal_error";
            Logger.LogWarning(_activeHttpId == null ? "follow " + detail : "HTTP command " + _activeHttpId + " aborted: " + reason);
            _httpStore?.Complete(_activeHttpId, "aborted", reason); _activeHttpId = null;
            _workModeActive = false;
        }
        private void ObserveHttp(FollowVerifier verifier, FollowStatus status)
        {
            if (_activeHttpId == null || _httpStore == null) return;
            if (status == FollowStatus.Aborted) return; // callback owns terminal abort
            if (status == FollowStatus.NotConfirmed)
            { _httpStore.Complete(_activeHttpId, "not_confirmed", "observation_window_expired"); _activeHttpId = null; return; }
            _httpStore.Observe(_activeHttpId, ObservationCode(status), ObservationCode(verifier.HighestObservation), status == FollowStatus.Indeterminate ? "uniqueness_not_fresh" : null);
        }
    }
}
