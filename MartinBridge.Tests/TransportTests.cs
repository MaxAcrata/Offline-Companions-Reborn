using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Sockets;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using MartinBridge;
using MartinBridge.Http;

namespace MartinBridge.Tests
{
    public static class TransportTests
    {
        private static Action<string, bool, string> _check;
        private static void Check(string name, bool value) => _check("HTTP: " + name, value, "");
        private static string Secret()
        {
            var bytes = new byte[32]; using (var rng = RandomNumberGenerator.Create()) rng.GetBytes(bytes);
            return BitConverter.ToString(bytes).Replace("-", "").ToLowerInvariant();
        }
        private static HttpOptions Options() => new HttpOptions { Enabled = true, Token = Secret() };
        private static readonly byte[] Body = Encoding.UTF8.GetBytes("{\"command\":\"follow_player\"}");
        private static string Payload(string id, string command = "follow_player") => JsonCodec.Encode(JsonCodec.Map("command", command, "client_request_id", id));
        private static string Id(ApiReply response)
        {
            const string marker = "\"command_id\":\""; int start = response.Json.IndexOf(marker, StringComparison.Ordinal) + marker.Length;
            return response.Json.Substring(start, response.Json.IndexOf('"', start) - start);
        }
        public static void Run(Action<string, bool, string> check, string[] args)
        {
            _check = check;
            Protocol(); StoreAndDispatch(); IdempotencyRetention(); Lifecycle(); LiveSockets(); SourceBoundary(args);
        }
        private static void Protocol()
        {
            var o = Options(); var store = new HttpCommandStore(); var router = new ApiRouter(o, store, "test");
            string auth = "Bearer " + o.Token;
            Check("disabled by default", !new HttpOptions().Enabled && !new HttpOptions().Valid);
            foreach (string bad in new[] { "", "short", new string('g', 64) })
            { var opt = Options(); opt.Token = bad; using (var transport = new HttpTransport(opt, store, "test")) Check("bad secret fails closed", !transport.Start(out _)); }
            foreach (string host in new[] { "0.0.0.0", "localhost", "::", "192.168.1.2", "*" })
            { var opt = Options(); opt.Host = host; using (var transport = new HttpTransport(opt, store, "test")) Check("non-loopback refused", !transport.Start(out _)); }
            foreach (string path in new[] { "/v1/health", "/v1/state", "/v1/commands", "/v1/commands/missing" })
            {
                Check("every route requires auth", router.Route("GET", path, null, null, new byte[0]).Code == 401);
                Check("wrong token rejected", router.Route("GET", path, "Bearer " + Secret(), null, new byte[0]).Code == 401);
            }
            Check("health works without game", router.Route("GET", "/v1/health", auth, null, new byte[0]).Code == 200);
            Check("initial state unknown/stale", store.State().Json.Contains("\"stale\":true") && store.State().Json.Contains("\"companion\":null"));
            Check("unknown route", router.Route("GET", "/v1/unknown", auth, null, new byte[0]).Code == 404);
            Check("query secret route not supported", router.Route("GET", "/v1/health?token=x", auth, null, new byte[0]).Code == 404);
            var method = router.Route("DELETE", "/v1/commands", auth, null, new byte[0]);
            Check("405 with Allow", method.Code == 405 && method.Allow == "POST");
            Check("415", router.Route("POST", "/v1/commands", auth, "text/plain", Body).Code == 415);
            Check("413", router.Route("POST", "/v1/commands", auth, "application/json", new byte[4097]).Code == 413);
            Check("invalid UTF8", router.Route("POST", "/v1/commands", auth, "application/json", new byte[] { 255 }).Code == 400);
            foreach (string json in new[] { "", "{}", "[]", "null", "{", "{\"command\":{}}", "{\"command\":[]}", "{\"command\":null}",
                "{\"command\":\"attack\"}", "{\"command\":\"follow_player\",\"extra\":\"x\"}", "{\"command\":\"follow_player\",\"client_request_id\":\"bad\"}",
                "{\"command\":\"follow_player\",\"command\":\"follow_player\"}", "{\"command\":\"follow_player\",}", "{\"command\":\"follow_player\"}x" })
                Check("strict body validation", router.Route("POST", "/v1/commands", auth, "application/json", Encoding.UTF8.GetBytes(json)).Code == 400);
            var accepted = router.Route("POST", "/v1/commands", auth, "application/json; charset=utf-8", Body);
            Check("202 only queued/not_called", accepted.Code == 202 && accepted.Json.Contains("\"status\":\"queued\"") && accepted.Json.Contains("\"invocation\":\"not_called\""));
            Check("no response token", !accepted.Json.Contains(o.Token));
            var culture = CultureInfo.CurrentCulture;
            try
            {
                CultureInfo.CurrentCulture = new CultureInfo("ru-RU");
                Check("invariant numbers and finite JSON", JsonCodec.Encode(JsonCodec.Map("number", 1.25f, "nan", float.NaN, "infinity", double.PositiveInfinity)) == "{\"number\":1.25,\"nan\":null,\"infinity\":null}");
                Check("escaped strings", JsonCodec.Encode("a\r\n\"\\").Contains("\\r\\n\\\"\\\\"));
            }
            finally { CultureInfo.CurrentCulture = culture; }
        }
        private static void StoreAndDispatch()
        {
            double time = 0; var store = new HttpCommandStore(16, () => time); var session = new SessionStamp(1, 42, true);
            store.Publish(session, "{\"api_version\":\"1\",\"companion\":null}");
            string request = Guid.NewGuid().ToString("D"); var one = store.Enqueue("follow_player", request); string id = Id(one);
            Check("dedup stable ID", Id(store.Enqueue("follow_player", request)) == id);
            Check("different command with same ID conflict", store.Enqueue("attack", request).Code == 409);
            Check("main queue yields once", store.TryTake(session, out PendingCommand pending) && pending.Id == id && !store.TryTake(session, out _));
            store.Called(id); store.Observe(id, "indeterminate", "approach_observed", "uniqueness_not_fresh"); store.Complete(id, "not_confirmed", "observation_window_expired");
            string result = store.Get(id).Json;
            Check("honest terminal semantics", result.Contains("\"status\":\"completed\"") && result.Contains("\"execution_verified\":false") && result.Contains("\"invocation\":\"called\"") && result.Contains("\"highest\":\"approach_observed\""));
            time = 61; Check("terminal TTL", store.Get(id).Code == 404);
            Check("expired UUID creates new request", Id(store.Enqueue("follow_player", request)) != id);
            var commands = new HttpCommandStore(); commands.Publish(session, "{}");
            foreach (string cmd in new[] { "follow_player", "gather_wood", "gather_stone", "repair_restock" })
            {
                var accepted = commands.Enqueue(cmd, null);
                Check("command accepted: " + cmd, accepted.Code == 202 && accepted.Json.Contains("\"command\":\"" + cmd + "\""));
                commands.TryTake(session, out PendingCommand taken);
                Check("command routed with name: " + cmd, taken != null && taken.Command == cmd);
            }
            Check("unknown command rejected", commands.Enqueue("attack", null).Code == 400);
            Check("legacy gather modes rejected", commands.Enqueue("gather_ore", null).Code == 400 && commands.Enqueue("restock", null).Code == 400);
            var queue = new HttpCommandStore(); queue.Publish(session, "{}");
            for (int i = 0; i < 16; i++) Check("bounded queue slot", queue.Enqueue("follow_player", null).Code == 202);
            Check("queue full 503", queue.Enqueue("follow_player", null).Code == 503);
            var expired = new HttpCommandStore(clock: () => time); expired.Publish(session, "{}"); var r = expired.Enqueue("follow_player", null); time += 2.1;
            expired.TryTake(session, out PendingCommand noCall);
            Check("queue TTL refuses without action", noCall == null && expired.Get(Id(r)).Json.Contains("queue_expired"));
            var menu = new HttpCommandStore(); var inMenu = menu.Enqueue("follow_player", null); menu.TryTake(session, out noCall);
            Check("menu enqueue cannot run after entering", noCall == null && menu.Get(Id(inMenu)).Json.Contains("session_unavailable"));
            var worlds = new HttpCommandStore(); worlds.Publish(session, "{}"); var old = worlds.Enqueue("follow_player", null); worlds.TryTake(new SessionStamp(2, 77, true), out noCall);
            Check("changed world cannot dispatch", noCall == null && worlds.Get(Id(old)).Json.Contains("world_changed"));
            var publishChange = new HttpCommandStore(); publishChange.Publish(session, "{}"); var cancelled = publishChange.Enqueue("follow_player", null);
            publishChange.Publish(new SessionStamp(2, 77, true), "{}");
            Check("publication invalidates queued old-world requests", publishChange.Get(Id(cancelled)).Json.Contains("world_changed") && !publishChange.TryTake(new SessionStamp(2, 77, true), out _));
            var sameWorld = new HttpCommandStore(); sameWorld.Publish(session, "{}"); var epoch = sameWorld.Enqueue("follow_player", null); sameWorld.TryTake(new SessionStamp(2, 42, true), out noCall);
            Check("same world new epoch cannot dispatch", noCall == null && sameWorld.Get(Id(epoch)).Json.Contains("world_changed"));
            var withoutSnapshot = new HttpCommandStore(); withoutSnapshot.Publish(session, "{}", false);
            Check("failed snapshot explicitly stale", withoutSnapshot.State().Json.Contains("\"stale\":true"));
            var noSnapshotCommand = withoutSnapshot.Enqueue("follow_player", null); withoutSnapshot.TryTake(session, out _);
            Check("no-snapshot stamp cannot authorize action", withoutSnapshot.Get(Id(noSnapshotCommand)).Json.Contains("session_unavailable"));
            var uuidCap = new HttpCommandStore(); uuidCap.Publish(session, "{}");
            for (int i = 0; i < 128; i++) { var a = uuidCap.Enqueue("follow_player", Guid.NewGuid().ToString("D")); uuidCap.TryTake(session, out _); uuidCap.Refuse(Id(a), "binding_unavailable"); }
            Check("session UUID table bounded", uuidCap.Enqueue("follow_player", Guid.NewGuid().ToString("D")).Code == 503);
            uuidCap.Publish(new SessionStamp(2, 42, true), "{}");
            Check("new epoch resets UUID capacity", uuidCap.Enqueue("follow_player", Guid.NewGuid().ToString("D")).Code == 202);
            time = 100; var stale = new HttpCommandStore(clock: () => time); stale.Publish(session, "{}"); time += 3;
            Check("publication stale after 2 seconds", stale.State().Json.Contains("\"stale\":true"));
            var staleCommand = stale.Enqueue("follow_player", null); stale.TryTake(session, out noCall);
            Check("stale publication cannot authorize", noCall == null && stale.Get(Id(staleCommand)).Json.Contains("session_unavailable"));
            var history = new HttpCommandStore(); history.Publish(session, "{}");
            for (int i = 0; i < 128; i++) { var a = history.Enqueue("follow_player", null); history.TryTake(session, out _); history.Called(Id(a)); }
            Check("history bounded without evicting active", history.Enqueue("follow_player", null).Code == 503);
            history.Stop(); Check("shutdown refuses new commands", history.Enqueue("follow_player", null).Code == 503);
            Check("shutdown aborts observing records", history.Health("test").Json.Contains("stopped"));
        }
        private static void IdempotencyRetention()
        {
            var session = new SessionStamp(1, 42, true);
            double time = 0;
            var store = new HttpCommandStore(clock: () => time); store.Publish(session, "{}");
            string request = Guid.NewGuid().ToString("D"), id = Id(store.Enqueue("follow_player", request));
            time = 120;
            Check("queued UUID survives beyond terminal TTL", Id(store.Enqueue("follow_player", request)) == id && store.Get(id).Code == 200);
            store.TryTake(session, out PendingCommand pending);
            Check("old queued UUID still refuses by queue TTL", pending == null && store.Get(id).Json.Contains("queue_expired"));

            time = 0; store = new HttpCommandStore(clock: () => time); store.Publish(session, "{}");
            id = Id(store.Enqueue("follow_player", request));
            Check("UUID dispatched initially", store.TryTake(session, out pending) && pending.Id == id);
            store.Called(id);
            time = 120; store.Publish(session, "{}");
            Check("observing UUID never expires", Id(store.Enqueue("follow_player", request)) == id && store.Get(id).Json.Contains("observing"));
            Check("active UUID conflict preserved", store.Enqueue("attack", request).Code == 409);
            Check("active retry never requeues", !store.TryTake(session, out _));
            store.Complete(id, "not_confirmed", "observation_window_expired");
            time = 179.999;
            Check("terminal TTL starts at completion", store.Get(id).Code == 200 && Id(store.Enqueue("follow_player", request)) == id);
            Check("unexpired terminal conflict preserved", store.Enqueue("attack", request).Code == 409);
            Check("terminal retry never requeues", !store.TryTake(session, out _));
            time = 180; store.Publish(session, "{}");
            Check("terminal history expires at exactly 60 seconds", store.Get(id).Code == 404);
            var reused = store.Enqueue("follow_player", request);
            Check("expired UUID accepted with a new command ID", reused.Code == 202 && Id(reused) != id);
            Check("expired UUID dispatches new intention exactly once", store.TryTake(session, out pending) && pending.Id == Id(reused) && !store.TryTake(session, out _));
            Check("new UUID window deduplicates again", Id(store.Enqueue("follow_player", request)) == Id(reused) && !store.TryTake(session, out _));

            time = 0; var full = new HttpCommandStore(clock: () => time); full.Publish(session, "{}");
            string firstRequest = null, firstId = null, secondRequest = null, secondId = null;
            bool allAccepted = true;
            for (int i = 0; i < 128; i++)
            {
                string uuid = Guid.NewGuid().ToString("D"); var reply = full.Enqueue("follow_player", uuid);
                allAccepted &= reply.Code == 202;
                string commandId = Id(reply);
                allAccepted &= full.TryTake(session, out pending) && pending != null && pending.Id == commandId;
                full.Called(commandId);
                if (i == 0) { firstRequest = uuid; firstId = commandId; }
                if (i == 1) { secondRequest = uuid; secondId = commandId; }
            }
            Check("128 active UUIDs accepted and dispatched", allAccepted);
            time = 120; full.Publish(session, "{}");
            Check("active UUID overflow refuses after elapsed TTL", full.Enqueue("follow_player", Guid.NewGuid().ToString("D")).Code == 503);
            Check("oldest active UUID retained at full capacity", Id(full.Enqueue("follow_player", firstRequest)) == firstId && full.Get(firstId).Code == 200);
            full.Refuse(firstId, "binding_unavailable");
            Check("completion does not immediately free protected UUID", full.Enqueue("follow_player", Guid.NewGuid().ToString("D")).Code == 503);
            time = 179.999;
            Check("UUID capacity remains full just before TTL", full.Enqueue("follow_player", Guid.NewGuid().ToString("D")).Code == 503);
            time = 180; full.Publish(session, "{}");
            Check("expired terminal releases slot amid active UUIDs", full.Enqueue("follow_player", Guid.NewGuid().ToString("D")).Code == 202 && full.Get(firstId).Code == 404);
            Check("only expired slot released", full.Enqueue("follow_player", Guid.NewGuid().ToString("D")).Code == 503);
            Check("other active UUID remains protected", Id(full.Enqueue("follow_player", secondRequest)) == secondId && full.Get(secondId).Code == 200);

            // Evict terminal GET history without freeing the UUID protection window.
            time = 0; var evicted = new HttpCommandStore(clock: () => time); evicted.Publish(session, "{}");
            var uuids = new List<string>(); var ids = new List<string>();
            for (int i = 0; i < 128; i++)
            {
                // Distinct finish times make eviction order deterministic; tied timestamps have no ordering contract.
                time = i * 0.001;
                string uuid = Guid.NewGuid().ToString("D"); uuids.Add(uuid);
                var reply = evicted.Enqueue("follow_player", uuid); ids.Add(Id(reply));
                evicted.TryTake(session, out _); evicted.Refuse(Id(reply), "binding_unavailable");
            }
            time = 1;
            for (int i = 0; i < 128; i++)
            {
                var reply = evicted.Enqueue("follow_player", null);
                evicted.TryTake(session, out _); evicted.Complete(Id(reply), "aborted", "superseded");
            }
            Check("GET history evicts completed UUID records", ids.All(old => evicted.Get(old).Code == 404));
            Check("evicted history does not free unexpired UUID capacity", evicted.Enqueue("follow_player", Guid.NewGuid().ToString("D")).Code == 503);
            time = 59.999;
            bool dedup = true;
            for (int i = 0; i < uuids.Count; i++) dedup &= Id(evicted.Enqueue("follow_player", uuids[i])) == ids[i];
            Check("all evicted UUIDs still deduplicate before TTL", dedup && !evicted.TryTake(session, out _));
            Check("evicted UUID conflict still detected", evicted.Enqueue("attack", uuids[0]).Code == 409);
            time = 61; evicted.Publish(session, "{}");
            allAccepted = true;
            for (int i = 0; i < uuids.Count; i++)
            {
                var reply = evicted.Enqueue("follow_player", uuids[i]);
                allAccepted &= reply.Code == 202 && Id(reply) != ids[i];
                allAccepted &= evicted.TryTake(session, out pending) && pending != null && pending.Id == Id(reply);
                evicted.Refuse(Id(reply), "binding_unavailable");
            }
            Check("all evicted UUIDs reclaimed after TTL despite recent retries", allAccepted);
            Check("reclaimed table still bounded at 128", evicted.Enqueue("follow_player", Guid.NewGuid().ToString("D")).Code == 503);

            foreach (string verdict in new[] { "refused", "aborted", "not_confirmed" })
            {
                time = 0; var terminal = new HttpCommandStore(clock: () => time); terminal.Publish(session, "{}");
                id = Id(terminal.Enqueue("follow_player", request)); terminal.TryTake(session, out _);
                if (verdict == "refused") terminal.Refuse(id, "binding_unavailable");
                else { terminal.Called(id); terminal.Complete(id, verdict, "test_terminal"); }
                time = 59.999;
                Check(verdict + " UUID protected before TTL", Id(terminal.Enqueue("follow_player", request)) == id && !terminal.TryTake(session, out _));
                time = 60;
                Check(verdict + " UUID expires at TTL", Id(terminal.Enqueue("follow_player", request)) != id && terminal.Get(id).Code == 404);
            }

            time = 0; var longSession = new HttpCommandStore(clock: () => time);
            bool sequential = true, retries = true, honest = true;
            var commandIds = new HashSet<string>(); string firstLongId = null;
            for (int i = 0; i < 1024; i++)
            {
                longSession.Publish(session, "{}");
                string uuid = Guid.NewGuid().ToString("D"); var reply = longSession.Enqueue("follow_player", uuid);
                if (reply.Code != 202) { sequential = false; break; }
                id = Id(reply);
                if (i == 0) firstLongId = id;
                sequential &= commandIds.Add(id) && longSession.TryTake(session, out pending) && pending != null && pending.Id == id;
                longSession.Called(id); longSession.Complete(id, "not_confirmed", "observation_window_expired");
                retries &= Id(longSession.Enqueue("follow_player", uuid)) == id && !longSession.TryTake(session, out _);
                honest &= longSession.Get(id).Json.Contains("\"execution_verified\":false");
                time += 1;
            }
            Check("long session dispatches 1024 unique commands without epoch change", sequential && commandIds.Count == 1024);
            Check("long session retries never dispatch twice", retries);
            Check("long session never claims verified execution", honest);
            Check("long session removes expired GET history", longSession.Get(firstLongId).Code == 404);
            int extraAccepted = 0;
            for (int i = 0; i < 129; i++)
            {
                var reply = longSession.Enqueue("follow_player", Guid.NewGuid().ToString("D"));
                if (reply.Code != 202) break;
                extraAccepted++; longSession.TryTake(session, out _); longSession.Refuse(Id(reply), "binding_unavailable");
            }
            // At t=1024, 59 previous terminal records are younger than 60s: 128 - 59 slots.
            Check("long session retains bounded UUID and record capacity", extraAccepted == 69 && longSession.Enqueue("follow_player", Guid.NewGuid().ToString("D")).Code == 503);
        }
        private static void Lifecycle()
        {
            var session = new SessionStamp(1, 42, true); var store = new HttpCommandStore(); store.Publish(session, "{}");
            string active = null; int calls = 0; int mainThread = Thread.CurrentThread.ManagedThreadId;
            var core = new BridgeCore(null, _ => { store.Complete(active, "aborted", "superseded"); active = null; }); core.UpdateSession(true, 42);
            Func<string, Candidate> candidate = owner => new Candidate { CompanionId = "A", Name = "Martin", Owner = owner };
            var owned = new List<Candidate> { candidate("p") };
            Func<List<Candidate>, StartCommandRequest> req = candidates => new StartCommandRequest { Candidates = candidates, ExpectedName = "Martin", LocalOwner = "p", PlayerAlive = true, WorldUid = 42, PlayerId = "p", PlayerInstanceId = 2, NpcInstanceId = 1, NpcZdoId = "z", DistAtCall = 10 };
            // Background enqueue has no game delegate. Only the fake main-thread dispatcher invokes core.
            ApiReply queued = Task.Run(() => store.Enqueue("follow_player", null)).GetAwaiter().GetResult();
            Check("enqueue never calls game", calls == 0);
            store.TryTake(session, out PendingCommand dto);
            var start = core.TryStartCommand(req(owned));
            if (start.Started) { Check("dispatcher owns main thread", Thread.CurrentThread.ManagedThreadId == mainThread); calls++; active = dto.Id; store.Called(active); }
            Check("main dispatcher starts shared core", calls == 1 && core.Active != null);
            FollowVerifier previous = core.Active; core.TryStartCommand(req(owned)); // local F9 uses the SAME core
            Check("F9 supersedes HTTP observer", previous.Status == FollowStatus.Aborted && store.Get(Id(queued)).Json.Contains("superseded"));
            var q2 = store.Enqueue("follow_player", null); store.TryTake(session, out dto); previous = core.Active;
            core.TryStartCommand(req(owned)); active = dto.Id; store.Called(active);
            Check("HTTP supersedes F9 observer", previous.Status == FollowStatus.Aborted);
            core.Reset("F10"); Check("F10 resets sticky identity and observer", core.Active == null && core.BoundId == "" && store.Get(Id(q2)).Json.Contains("aborted"));
            core.Probe(owned, "Martin", "p");
            var playerBoundary = new BridgeCore(); playerBoundary.UpdateSession(true, 42);
            playerBoundary.TryStartCommand(req(owned)); int priorEpoch = playerBoundary.SessionEpoch;
            playerBoundary.AdvanceSessionEpoch("local player changed");
            Check("player replacement invalidates session evidence even with same world", playerBoundary.SessionEpoch == priorEpoch + 1 && playerBoundary.Active == null && playerBoundary.BoundId == "A");
            foreach (var denied in new[] { new List<Candidate>(), new List<Candidate> { candidate("foreign") }, new List<Candidate> { candidate("p"), candidate("p") }, new List<Candidate> { new Candidate { CompanionId = "A", Name = "Martin", Owner = "p", IsAlive = false } } })
                Check("HTTP and F9 share negative guards", !core.TryStartCommand(req(denied)).Started);
        }
        private static int FreePort()
        {
            var socket = new TcpListener(IPAddress.Loopback, 0); socket.Start(); int port = ((IPEndPoint)socket.LocalEndpoint).Port; socket.Stop(); return port;
        }
        private static string Wire(HttpOptions o, string method, string path, string extra = "", string body = "", bool authorized = true)
        {
            using (var client = new TcpClient())
            {
                client.Connect(IPAddress.Loopback, o.Port); client.ReceiveTimeout = 4000;
                using (NetworkStream stream = client.GetStream())
                {
                    byte[] bytes = Encoding.UTF8.GetBytes(method + " " + path + " HTTP/1.1\r\nHost: 127.0.0.1:" + o.Port
                        + "\r\n" + (authorized ? "Authorization: Bearer " + o.Token + "\r\n" : "") + extra + "\r\n" + body);
                    stream.Write(bytes, 0, bytes.Length);
                    return new StreamReader(stream, Encoding.UTF8).ReadToEnd();
                }
            }
        }
        private static void LiveSockets()
        {
            var o = Options(); o.Port = FreePort(); var store = new HttpCommandStore();
            using (var server = new HttpTransport(o, store, "test"))
            {
                Check("live listener starts", server.Start(out string diagnostic) && diagnostic == "http_ready");
                using (var conflict = new HttpTransport(o, store, "test")) Check("port conflict fail-closed", !conflict.Start(out _));
                string response = Wire(o, "GET", "/v1/health");
                Check("real HTTP 200/json/no-store", response.StartsWith("HTTP/1.1 200", StringComparison.Ordinal) && response.Contains("Cache-Control: no-store") && response.Contains("application/json") && !response.Contains(o.Token));
                Check("real HTTP auth", Wire(o, "GET", "/v1/health", authorized: false).StartsWith("HTTP/1.1 401", StringComparison.Ordinal));
                Check("real HTTP 405 Allow", Wire(o, "PUT", "/v1/state").Contains("Allow: GET"));
                Check("real HTTP 415", Wire(o, "POST", "/v1/commands", "Content-Length: 0\r\n").StartsWith("HTTP/1.1 415", StringComparison.Ordinal));
                Check("early 413 without reading huge body", Wire(o, "POST", "/v1/commands", "Content-Length: 4097\r\n").StartsWith("HTTP/1.1 413", StringComparison.Ordinal));
                Check("chunked rejected", Wire(o, "POST", "/v1/commands", "Transfer-Encoding: chunked\r\n").StartsWith("HTTP/1.1 400", StringComparison.Ordinal));
                Check("duplicate length rejected", Wire(o, "POST", "/v1/commands", "Content-Length: 0\r\nContent-Length: 0\r\n").StartsWith("HTTP/1.1 400", StringComparison.Ordinal));
                string id = Guid.NewGuid().ToString("D"), body = Payload(id);
                Func<string> post = () => Wire(o, "POST", "/v1/commands", "Content-Type: application/json\r\nContent-Length: " + Encoding.UTF8.GetByteCount(body) + "\r\n", body);
                string first = post(); Check("real POST 202 queued", first.StartsWith("HTTP/1.1 202", StringComparison.Ordinal) && first.Contains("queued"));
                Check("concurrent GET/POST bounded and stable", Task.WhenAll(Enumerable.Range(0, 12).Select(i => Task.Run(() => i % 2 == 0 ? post().Contains("202 Accepted") : Wire(o, "GET", "/v1/state").Contains("200 OK")))).GetAwaiter().GetResult().All(x => x));
                using (var disconnected = new TcpClient()) { disconnected.Connect(IPAddress.Loopback, o.Port); }
                using (var slowHeader = new TcpClient())
                {
                    slowHeader.Connect(IPAddress.Loopback, o.Port); slowHeader.ReceiveTimeout = 4000;
                    var clock = System.Diagnostics.Stopwatch.StartNew();
                    int closed = slowHeader.GetStream().ReadByte();
                    Check("idle request read timeout closes connection", closed == -1 && clock.Elapsed.TotalSeconds < 3.5);
                }
                Check("client disconnect does not kill server", Wire(o, "GET", "/v1/health").Contains("200 OK"));
                // Stop actively stalled reads and release the port within a finite budget.
                using (var slow = new TcpClient()) { slow.Connect(IPAddress.Loopback, o.Port); Thread.Sleep(30); server.Dispose(); }
            }
            using (var restarted = new HttpTransport(o, new HttpCommandStore(), "test")) Check("stop releases port/restart", restarted.Start(out _));
        }
        private static void SourceBoundary(string[] args)
        {
            // build.ps1 passes the absolute MartinBridge project source directory as args[0].
            // Never infer the audited worktree from the caller's working directory.
            if (args.Length == 0 || !Path.IsPathFullyQualified(args[0]) || !Directory.Exists(Path.Combine(args[0], "Http")))
            { Check("source boundary directory (pass absolute MartinBridge source directory)", false); return; }
            string root = args[0];
            foreach (string file in Directory.GetFiles(Path.Combine(root, "Http"), "*.cs"))
            {
                string code = File.ReadAllText(file);
                Check("transport independent of Unity: " + Path.GetFileName(file), !code.Contains("using UnityEngine") && !code.Contains("using Companions") && !code.Contains("GetComponent<") && !code.Contains("Player.m_localPlayer"));
            }
            string plugin = File.ReadAllText(Path.Combine(root, "MartinBridgePlugin.cs"));
            string adapter = File.ReadAllText(Path.Combine(root, "MartinBridgePlugin.Http.cs"));
            Check("F9 and HTTP share single guarded call",
                plugin.Split(new[] { "CompanionOrders.OrderFollowToggle(" }, StringSplitOptions.None).Length == 2
                && plugin.Split(new[] { "CompanionOrders.OrderWorkMode(" }, StringSplitOptions.None).Length == 2
                && plugin.Split(new[] { "CompanionOrders.OrderCombatStance(" }, StringSplitOptions.None).Length == 2
                && adapter.Contains("StartFollowTest(pending.Id)") && adapter.Contains("StartWorkModeCommand(pending.Id, pending.Command)")
                && adapter.Contains("StanceCommands.IsStance(pending.Command)") && adapter.Contains("StartStanceCommand(pending.Id, pending.Command)"));
            // Cross-teardown ordering (review finding: record corruption + history leak).
            // Bounded-region order checks, not bare string presence: each search starts at
            // the owning method's marker so markers from the sibling method cannot satisfy it.
            int followStart = plugin.IndexOf("private string StartFollowTest", StringComparison.Ordinal);
            int workStart = plugin.IndexOf("private string StartWorkModeCommand", StringComparison.Ordinal);
            int guardPass = plugin.IndexOf("outcome.Started", followStart, StringComparison.Ordinal);
            int teardown = plugin.IndexOf("A follow command supersedes any live observation", followStart, StringComparison.Ordinal);
            int idAssign = plugin.IndexOf("_activeHttpId = httpId", teardown, StringComparison.Ordinal);
            int followCall = plugin.IndexOf("CompanionOrders.OrderFollowToggle(setup,", followStart, StringComparison.Ordinal);
            Check("follow tears down live work-mode before taking the id",
                followStart >= 0 && guardPass > followStart && teardown > guardPass
                && idAssign > teardown && followCall > idAssign
                && plugin.IndexOf("Complete(_activeHttpId, \"aborted\", \"superseded\")", teardown, StringComparison.Ordinal) < idAssign);
            Check("follow toggle facade runs after the same guards",
                followCall > guardPass && plugin.IndexOf("ClaimOwnership()", followStart, StringComparison.Ordinal) < followCall);
            // S28-1: the plugin must read follow through the public facade, never
            // CompanionSetup.GetFollow (internal to the Companions assembly).
            int readFollow = plugin.IndexOf("CompanionOrders.TryReadFollow(setup,", followStart, StringComparison.Ordinal);
            Check("follow read-back goes through the public facade",
                readFollow > followCall && !plugin.Contains("setup.GetFollow()"));
            int gate = plugin.IndexOf("CommandGate.AllowCommand", workStart, StringComparison.Ordinal);
            int validate = plugin.IndexOf("ValidateForCommand", gate, StringComparison.Ordinal);
            int supersede = plugin.IndexOf("Supersede only after every guard passed", workStart, StringComparison.Ordinal);
            int workCall = plugin.IndexOf("CompanionOrders.OrderWorkMode(setup, mode)", workStart, StringComparison.Ordinal);
            Check("work-mode supersedes only after guards pass",
                workStart >= 0 && gate > workStart && validate > gate && supersede > validate && supersede < workCall);
            int toggleCall = plugin.IndexOf("CompanionOrders.OrderWorkModeToggle(", workStart, StringComparison.Ordinal);
            int toggleFacts = plugin.IndexOf("SetModeFacts(", workStart, StringComparison.Ordinal);
            Check("toggle facade runs after the same guards and records mode facts",
                toggleCall > validate && toggleFacts > toggleCall);
            int stanceStart = plugin.IndexOf("private string StartStanceCommand", StringComparison.Ordinal);
            int stanceGate = plugin.IndexOf("CommandGate.AllowCommand", stanceStart, StringComparison.Ordinal);
            int stanceValidate = plugin.IndexOf("ValidateForCommand", stanceGate, StringComparison.Ordinal);
            int stanceCall = plugin.IndexOf("CompanionOrders.OrderCombatStance(setup, stance, out", stanceStart, StringComparison.Ordinal);
            int stanceRecord = plugin.IndexOf("StanceCommands.RecordOutcome", stanceStart, StringComparison.Ordinal);
            Check("stance runs the same guards before the facade call",
                stanceStart >= 0 && stanceGate > stanceStart && stanceValidate > stanceGate
                && stanceCall > stanceValidate && stanceRecord > stanceCall);
            Check("HTTP adapter dispatch bounded per tick", adapter.Contains("i < 4") && adapter.Contains("budget.Elapsed.TotalMilliseconds < 1"));
            Check("HTTP command mapping receives core abort and observation", plugin.Contains("OnCoreAbort") && plugin.Contains("ObserveHttp(v, st)"));
        }

    }
}
