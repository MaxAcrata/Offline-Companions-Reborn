using System;
using System.Collections.Generic;
using System.Text.Json;
using MartinBridge.Http;

namespace MartinBridge.Tests
{
    /// <summary>
    /// MARTIN-BRIDGE-CONTEXT-02 pure-serializer checks: biome identifiers, the
    /// A15 perception contract values, the new context fields on the
    /// health/default state payloads, and the complete state snapshot the HTTP
    /// API actually serves. No Unity types are touched here; the Unity-side
    /// collectors are compiled only into the plugin.
    /// </summary>
    internal static class ContextTests
    {
        public static void Run(Action<string, bool, string> check)
        {
            Console.WriteLine("-- CONTEXT-02: biome identifiers --");
            BiomeChecks(check);

            Console.WriteLine("-- CONTEXT-02: perception contract values --");
            PerceptionChecks(check);

            Console.WriteLine("-- CONTEXT-02: state and health payload additions --");
            PayloadChecks(check);

            Console.WriteLine("-- CONTEXT-02: full state snapshot over GET /v1/state --");
            SnapshotPathChecks(check);

            Console.WriteLine("-- CONTEXT-02: biome sample cache identity --");
            BiomeCacheChecks(check);
        }

        private static void BiomeChecks(Action<string, bool, string> check)
        {
            check("biome: Meadows", BiomeValues.Canonical("Meadows") == BiomeValues.Meadows, null);
            check("biome: BlackForest", BiomeValues.Canonical("BlackForest") == BiomeValues.BlackForest, null);
            check("biome: Swamp", BiomeValues.Canonical("Swamp") == BiomeValues.Swamp, null);
            check("biome: Mountain", BiomeValues.Canonical("Mountain") == BiomeValues.Mountain, null);
            check("biome: Plains", BiomeValues.Canonical("Plains") == BiomeValues.Plains, null);
            check("biome: Mistlands", BiomeValues.Canonical("Mistlands") == BiomeValues.Mistlands, null);
            check("biome: Ocean", BiomeValues.Canonical("Ocean") == BiomeValues.Ocean, null);
            check("biome: DeepNorth", BiomeValues.Canonical("DeepNorth") == BiomeValues.DeepNorth, null);
            // The game enum member is AshLands; the contract identifier is Ashlands.
            check("biome: AshLands -> Ashlands", BiomeValues.Canonical("AshLands") == BiomeValues.Ashlands, null);
            check("biome: case insensitive", BiomeValues.Canonical("ashlands") == BiomeValues.Ashlands, null);
            check("biome: spaces ignored", BiomeValues.Canonical("black forest") == BiomeValues.BlackForest, null);
            check("biome: underscores ignored", BiomeValues.Canonical("Black_Forest") == BiomeValues.BlackForest, null);

            check("biome: null input is unknown", BiomeValues.Canonical(null) == null, null);
            check("biome: empty input is unknown", BiomeValues.Canonical("") == null, null);
            check("biome: None is unknown", BiomeValues.Canonical("None") == null, null);
            check("biome: All is unsupported", BiomeValues.Canonical("All") == null, null);
            check("biome: Edge is unsupported", BiomeValues.Canonical("Edge") == null, null);
            check("biome: garbage is unknown", BiomeValues.Canonical("LavaLand") == null, null);
            // Boundary: a combined flags value is never reduced to one biome.
            check("biome: combined flags stay unknown", BiomeValues.Canonical("Meadows, BlackForest") == null, null);

            check("biome: nine canonical identifiers", BiomeValues.Identifiers.Length == 9, BiomeValues.Identifiers.Length.ToString());
            check("biome: IsKnown true", BiomeValues.IsKnown("Ashlands"), null);
            check("biome: IsKnown false for null", !BiomeValues.IsKnown(null), null);
            check("biome: IsKnown false for raw enum", !BiomeValues.IsKnown("AshLands"), null);
        }

        private static void PerceptionChecks(Action<string, bool, string> check)
        {
            check("perception: contract id", PerceptionValues.Contract == "a15_v1", PerceptionValues.Contract);
            check("perception: scan radius unchanged", PerceptionValues.DefaultRadiusM == 50f, null);
            check("perception: observation cap unchanged", PerceptionValues.MaxObservations == 16, null);

            Dictionary<string, object> unavailable = PerceptionValues.Unavailable("observer_invalid");
            check("perception: unavailable status", (string)unavailable["status"] == "unavailable", null);
            check("perception: unavailable reason kept", (string)unavailable["reason"] == "observer_invalid", null);
            check("perception: unavailable has empty list", ((List<object>)unavailable["observations"]).Count == 0, null);
            check("perception: unavailable keeps method", (string)unavailable["method"] == "bounded_character_scan+los_v1", null);

            Dictionary<string, object> unsupported = PerceptionValues.Unsupported();
            check("perception: unsupported status", (string)unsupported["status"] == "unsupported", null);
            check("perception: unsupported reason", (string)unsupported["reason"] == "perception_unsupported", null);

            var one = new List<Dictionary<string, object>>
            {
                PerceptionValues.Observation("a:1", "greyling", true, true, true, 15f, 9f, 12f, 1, 30f, 30f, null)
            };
            Dictionary<string, object> available = PerceptionValues.Available("cid", "42", 3, "2026-12-06T00:00:00Z", 50f, false, one);
            check("perception: available status", (string)available["status"] == "available", null);
            check("perception: available not truncated", (bool)available["truncated"] == false, null);
            check("perception: available carries observations", ((List<object>)available["observations"]).Count == 1, null);
            check("perception: available keeps provenance", (string)available["observer_companion_id"] == "cid" && (string)available["world_uid"] == "42", null);

            var many = new List<Dictionary<string, object>>();
            for (int i = 0; i < PerceptionValues.MaxObservations + 4; i++)
            {
                many.Add(PerceptionValues.Observation("id" + i, "boar", true, true, true, 5f, 3f, 4f, 1));
            }

            Dictionary<string, object> capped = PerceptionValues.Available("cid", "42", 3, "2026-12-06T00:00:00Z", 50f, false, many);
            check("perception: over-cap becomes partial", (string)capped["status"] == "partial", null);
            check("perception: over-cap truncated", (bool)capped["truncated"] == true, null);
            check("perception: over-cap bounded to 16", ((List<object>)capped["observations"]).Count == PerceptionValues.MaxObservations, null);

            check("perception: missing world is unavailable",
                (string)PerceptionValues.Available("cid", null, 3, "2026-12-06T00:00:00Z", 50f, false, one)["status"] == "unavailable", null);
            check("perception: missing observer is unavailable",
                (string)PerceptionValues.Available(null, "42", 3, "2026-12-06T00:00:00Z", 50f, false, one)["status"] == "unavailable", null);
            check("perception: negative epoch is unavailable",
                (string)PerceptionValues.Available("cid", "42", -1, "2026-12-06T00:00:00Z", 50f, false, one)["status"] == "unavailable", null);

            // Observation shape guards: an invalid row is dropped, never invented.
            check("observation: rejects uppercase species", PerceptionValues.Observation("a:1", "Greyling", true, true, true, 10f, 1f, 1f) == null, null);
            check("observation: rejects over-long species", PerceptionValues.Observation("a:1", new string('x', 33), true, true, true, 10f, 1f, 1f) == null, null);
            check("observation: rejects empty id", PerceptionValues.Observation("", "boar", true, true, true, 10f, 1f, 1f) == null, null);
            check("observation: rejects negative distance", PerceptionValues.Observation("a:1", "boar", true, true, true, -1f, 1f, 1f) == null, null);
            check("observation: rejects distance over 100 m", PerceptionValues.Observation("a:1", "boar", true, true, true, 101f, 1f, 1f) == null, null);
            check("observation: rejects NaN distance", PerceptionValues.Observation("a:1", "boar", true, true, true, float.NaN, 1f, 1f) == null, null);
            check("observation: rejects out-of-bounds dx", PerceptionValues.Observation("a:1", "boar", true, true, true, 10f, 500f, 1f) == null, null);

            Dictionary<string, object> row = PerceptionValues.Observation("a:1", "greyling", true, null, true, 10f, 6f, 8f, 2, float.NaN, -5f, null);
            check("observation: unknown visibility stays null", row != null && row["visible"] == null, null);
            check("observation: invalid health becomes null", row != null && row["health"] == null, null);
            check("observation: invalid max health becomes null", row != null && row["max_health"] == null, null);
            check("observation: raw level 2 -> 1 star", row != null && (int?)row["stars"] == 1, null);

            Dictionary<string, object> starless = PerceptionValues.Observation("a:1", "boar", true, true, true, 10f, 6f, 8f, 4);
            check("observation: out-of-range raw level -> null stars", starless != null && starless["stars"] == null, null);
            Dictionary<string, object> noLevel = PerceptionValues.Observation("a:1", "boar", true, true, true, 10f, 6f, 8f, null);
            check("observation: missing raw level -> null stars", noLevel != null && noLevel["stars"] == null, null);

            var withNull = new List<Dictionary<string, object>> { null, PerceptionValues.Observation("a:1", "boar", true, true, true, 10f, 1f, 1f) };
            check("perception: null rows are skipped",
                ((List<object>)PerceptionValues.Available("cid", "42", 3, "2026-12-06T00:00:00Z", 50f, false, withNull)["observations"]).Count == 1, null);

            check("species map: Greyling", PerceptionValues.SpeciesCode("Greyling") == "greyling", null);
            check("species map: Greyling(Clone)", PerceptionValues.SpeciesCode("Greyling(Clone)") == "greyling", null);
            check("species map: AshLands-free unknown", PerceptionValues.SpeciesCode("Skeleton_Meadows_noarcher") == "unknown", null);
            check("species map: null prefab", PerceptionValues.SpeciesCode(null) == "unknown", null);
            check("species map: Skeleton", PerceptionValues.SpeciesCode("Skeleton") == "skeleton", null);
            check("species map: Skeleton(Clone)", PerceptionValues.SpeciesCode("Skeleton(Clone)") == "skeleton", null);
            check("species map: Hare", PerceptionValues.SpeciesCode("Hare") == "hare", null);
            check("species map: Hare(Clone)", PerceptionValues.SpeciesCode("Hare(Clone)") == "hare", null);
            check("species map: TrainingDummy is non-creature",
                PerceptionValues.SpeciesCode("piece_TrainingDummy") == PerceptionValues.NonCreature, null);
            check("species map: TrainingDummy(Clone) is non-creature",
                PerceptionValues.SpeciesCode("piece_TrainingDummy(Clone)") == PerceptionValues.NonCreature, null);
            check("non-creature: piece_ prefix", PerceptionValues.IsNonCreature("piece_WoodWall"), null);
            check("non-creature: deer is creature", !PerceptionValues.IsNonCreature("Deer"), null);
            check("non-creature: unknown is not marked", !PerceptionValues.IsNonCreature("Skeleton_Meadows_noarcher"), null);
            check("species map: non_creature is shape-legal",
                PerceptionValues.Observation("a:1", PerceptionValues.NonCreature, true, true, false, 5f, 1f, 1f) != null, null);
        }

        private static void PayloadChecks(Action<string, bool, string> check)
        {
            var store = new HttpCommandStore();
            string health = store.Health("0.2.0-a").Json;
            check("health: api version kept", health.Contains("\"api_version\":\"1\""), health);
            check("health: transport kept", health.Contains("\"transport\":\"ready\""), health);
            check("health: capability advertised", health.Contains("\"perception_contract\":\"a15_v1\""), health);
            check("health: no contract value leaked as null", !health.Contains("\"perception_contract\":null"), health);

            string initial = store.State().Json;
            check("state: stale before first snapshot", initial.Contains("\"stale\":true"), initial);
            check("state: player key present before first snapshot", initial.Contains("\"player\":null"), initial);
            check("state: companion key present before first snapshot", initial.Contains("\"companion\":null"), initial);
            check("state: binding still first after stale", initial.IndexOf("\"binding\"", StringComparison.Ordinal) > 0, initial);
        }

        // ---------------------------------------------------------------- snapshot path

        // Fixed publication clock: the store must never mark these snapshots stale
        // just because the checks take longer than the 2 s publication window.
        private const double Now = 1000;

        private static HttpOptions Options() =>
            new HttpOptions { Enabled = true, Token = Secret() };

        private static string Secret()
        {
            var bytes = new byte[32];
            using (var rng = System.Security.Cryptography.RandomNumberGenerator.Create()) rng.GetBytes(bytes);
            return BitConverter.ToString(bytes).Replace("-", "").ToLowerInvariant();
        }

        private static SessionStamp Stamp() => new SessionStamp(3, 42, true);

        private static Dictionary<string, object> PerceptionWith(params Dictionary<string, object>[] rows)
        {
            var list = new List<Dictionary<string, object>>(rows);
            return PerceptionValues.Available("cid", "42", 3, "2026-12-06T00:00:00Z", 50f, false, list);
        }

        private static Dictionary<string, object> ObservationRow(float distance = 15f) =>
            PerceptionValues.Observation("cid:1", "greyling", true, true, true, distance, 9f, 12f, 1, 30f, 30f, null);

        /// <summary>
        /// The production sequence end to end: the same producer helpers the
        /// plugin calls (PerceptionValues / StateEnvelope) into JsonCodec, the
        /// store, and the real GET /v1/state router reply.
        /// </summary>
        private static string Serve(Action<string, bool, string> check, Dictionary<string, object> perception, object player, object companion)
        {
            var options = Options();
            var store = new HttpCommandStore(16, () => Now);
            var router = new ApiRouter(options, store, "0.2.0-a");
            var stamp = Stamp();
            string document = StateEnvelope.Snapshot(stamp, "2026-12-06T00:00:00.0000000Z", "bound", null, "cid", player, companion);
            store.Publish(stamp, document);
            ApiReply reply = router.Route("GET", "/v1/state", "Bearer " + options.Token, null, new byte[0]);
            check("state: GET /v1/state answers 200", reply.Code == 200, reply.Json);
            check("state: served snapshot is not stale", Parse(reply.Json).GetProperty("stale").GetBoolean() == false, reply.Json);
            return reply.Json;
        }

        // The JsonDocument is deliberately not disposed: JsonElement values stay
        // bound to it, and the harness is short-lived.
        private static JsonElement Parse(string json) => JsonDocument.Parse(json).RootElement;

        private static bool Parses(string json)
        {
            try { using (JsonDocument.Parse(json)) return true; }
            catch (Exception) { return false; }
        }

        private static void SnapshotPathChecks(Action<string, bool, string> check)
        {
            Dictionary<string, object> companionWithOne = StateEnvelope.Companion(
                "Martin", true, 24f, 100f, 1f, 2f, 3f, 1, "GatherWood / добыча дерева", 8.2f, "Swamp",
                PerceptionWith(ObservationRow()));

            // --- non-empty observation array -------------------------------
            string one = Serve(check, PerceptionWith(ObservationRow()), StateEnvelope.Player(85f, 100f, "Swamp"), companionWithOne);
            check("state: non-empty observations serialize", Parses(one), one);
            JsonElement root = Parse(one);
            JsonElement observations = root.GetProperty("companion").GetProperty("perception").GetProperty("observations");
            check("state: one observation row served", observations.GetArrayLength() == 1, one);
            check("state: observation identity served", observations[0].GetProperty("species_code").GetString() == "greyling", one);
            check("state: observation distance served", Math.Abs(observations[0].GetProperty("distance_m").GetSingle() - 15f) < 0.001f, one);
            check("state: perception status available", root.GetProperty("companion").GetProperty("perception").GetProperty("status").GetString() == "available", one);
            check("state: perception provenance kept", root.GetProperty("companion").GetProperty("perception").GetProperty("world_uid").GetString() == "42", one);
            // Pre-existing fields and command-facing values are unchanged.
            check("state: legacy api/session fields kept",
                root.GetProperty("api_version").GetString() == "1"
                && root.GetProperty("game_session").GetString() == "active"
                && root.GetProperty("session_epoch").GetInt32() == 3
                && root.GetProperty("world_uid").GetString() == "42"
                && root.GetProperty("observed_at_utc").GetString() == "2026-12-06T00:00:00.0000000Z", one);
            check("state: binding block kept",
                root.GetProperty("binding").GetProperty("status").GetString() == "bound"
                && root.GetProperty("binding").GetProperty("companion_id").GetString() == "cid", one);
            check("state: player block served",
                Math.Abs(root.GetProperty("player").GetProperty("health").GetSingle() - 85f) < 0.001f
                && root.GetProperty("player").GetProperty("biome").GetString() == "Swamp", one);
            check("state: companion block served",
                root.GetProperty("companion").GetProperty("name").GetString() == "Martin"
                && Math.Abs(root.GetProperty("companion").GetProperty("health").GetSingle() - 24f) < 0.001f
                && root.GetProperty("companion").GetProperty("mode_code").GetInt32() == 1
                && root.GetProperty("companion").GetProperty("biome").GetString() == "Swamp", one);

            // --- empty observation array (fresh complete scan) --------------
            string empty = Serve(check, PerceptionWith(), StateEnvelope.Player(85f, 100f, "Swamp"),
                StateEnvelope.Companion("Martin", true, 24f, 100f, 1f, 2f, 3f, 1, "GatherWood", 8.2f, "Swamp", PerceptionWith()));
            JsonElement emptyObservations = Parse(empty).GetProperty("companion").GetProperty("perception").GetProperty("observations");
            check("state: empty observations serialize as an array", emptyObservations.ValueKind == JsonValueKind.Array && emptyObservations.GetArrayLength() == 0, empty);

            // --- unavailable perception (no usable data) --------------------
            string unavailable = Serve(check, PerceptionValues.Unavailable("observer_invalid"),
                StateEnvelope.Player(85f, 100f, null),
                StateEnvelope.Companion("Martin", true, 24f, 100f, 1f, 2f, 3f, null, null, 8.2f, null, PerceptionValues.Unavailable("observer_invalid")));
            JsonElement unavailableBlock = Parse(unavailable).GetProperty("companion").GetProperty("perception");
            check("state: unavailable perception serializes",
                unavailableBlock.GetProperty("status").GetString() == "unavailable"
                && unavailableBlock.GetProperty("reason").GetString() == "observer_invalid"
                && unavailableBlock.GetProperty("observations").GetArrayLength() == 0, unavailable);
            check("state: unknown optional values stay null",
                Parse(unavailable).GetProperty("companion").GetProperty("mode_code").ValueKind == JsonValueKind.Null
                && Parse(unavailable).GetProperty("companion").GetProperty("mode_name").ValueKind == JsonValueKind.Null
                && Parse(unavailable).GetProperty("companion").GetProperty("biome").ValueKind == JsonValueKind.Null, unavailable);

            // --- truncated scan: over-cap rows become a bounded partial ------
            var many = new List<Dictionary<string, object>>();
            for (int i = 0; i < PerceptionValues.MaxObservations + 4; i++)
                many.Add(PerceptionValues.Observation("cid:" + i, "boar", true, true, true, 5f, 3f, 4f, 1));
            Dictionary<string, object> cappedBlock = PerceptionValues.Available("cid", "42", 3, "2026-12-06T00:00:00Z", 50f, false, many);
            string capped = Serve(check, cappedBlock, StateEnvelope.Player(85f, 100f, "Meadows"),
                StateEnvelope.Companion("Martin", true, 24f, 100f, 1f, 2f, 3f, 1, "GatherWood", 8.2f, "Meadows", cappedBlock));
            JsonElement cappedPerception = Parse(capped).GetProperty("companion").GetProperty("perception");
            check("state: truncated scan is partial",
                cappedPerception.GetProperty("status").GetString() == "partial"
                && cappedPerception.GetProperty("truncated").GetBoolean()
                && cappedPerception.GetProperty("observations").GetArrayLength() == PerceptionValues.MaxObservations, capped);

            // --- legacy shapes: unbound/old bridge documents still serve ------
            var legacyStore = new HttpCommandStore(16, () => Now);
            var legacyOptions = Options();
            var legacyRouter = new ApiRouter(legacyOptions, legacyStore, "0.2.0-a");
            legacyStore.Publish(Stamp(), StateEnvelope.Unavailable(Stamp()), false);
            ApiReply unavailableReply = legacyRouter.Route("GET", "/v1/state", "Bearer " + legacyOptions.Token, null, new byte[0]);
            JsonElement fallback = Parse(unavailableReply.Json);
            check("state: unavailable fallback stays stale and empty",
                unavailableReply.Code == 200
                && fallback.GetProperty("stale").GetBoolean()
                && fallback.GetProperty("binding").GetProperty("reason").GetString() == "state_unavailable"
                && fallback.GetProperty("player").ValueKind == JsonValueKind.Null
                && fallback.GetProperty("companion").ValueKind == JsonValueKind.Null, unavailableReply.Json);

            // --- commands keep their behaviour with a perception snapshot -----
            var commandStore = new HttpCommandStore(16, () => Now);
            var commandRouter = new ApiRouter(legacyOptions, commandStore, "0.2.0-a");
            commandStore.Publish(Stamp(), StateEnvelope.Snapshot(Stamp(), "2026-12-06T00:00:00.0000000Z", "bound", null, "cid",
                StateEnvelope.Player(85f, 100f, "Swamp"), companionWithOne));
            string request = Guid.NewGuid().ToString("D");
            string body = JsonCodec.Encode(JsonCodec.Map("command", "follow_player", "client_request_id", request));
            ApiReply accepted = commandRouter.Route("POST", "/v1/commands", "Bearer " + legacyOptions.Token, "application/json",
                System.Text.Encoding.UTF8.GetBytes(body));
            check("commands: still accepted after a perception snapshot",
                accepted.Code == 202 && accepted.Json.Contains("\"status\":\"queued\"") && accepted.Json.Contains("\"execution_verified\":false"), accepted.Json);
            bool dispatched = commandStore.TryTake(Stamp(), out PendingCommand pending);
            check("commands: queued command is dispatched by the main loop", dispatched && pending != null && pending.Command == "follow_player", null);
            check("commands: idempotent retry keeps one command",
                commandStore.Enqueue("follow_player", request).Json == accepted.Json, null);

            // --- encoder bounds stay explicit --------------------------------
            var tooMany = new List<object>();
            for (int i = 0; i < 33; i++) tooMany.Add(i);
            bool rejected = false;
            try { JsonCodec.Encode(JsonCodec.Map("items", tooMany)); }
            catch (ArgumentException) { rejected = true; }
            check("json: array encoder bound rejects over-cap lists", rejected, null);
            check("json: flat arrays still encode",
                JsonCodec.Encode(JsonCodec.Map("items", new List<object> { "a", 1, true, null })) == "{\"items\":[\"a\",1,true,null]}", null);
        }

        private static void BiomeCacheChecks(Action<string, bool, string> check)
        {
            var cache = new BiomeCache();
            check("biome cache: empty cache misses", !cache.TryGet("cid:1", 0f, 0f, 0f, out _), null);
            cache.Store("cid:1", 0f, 0f, 0f, "Meadows");
            check("biome cache: fresh sample hits", cache.TryGet("cid:1", 0.5f, 1.9f, 0f, out string hit) && hit == "Meadows", hit);
            check("biome cache: other entity key misses (new binding/instance)", !cache.TryGet("cid:2", 0.5f, 0f, 0f, out _), null);
            check("biome cache: stale sample misses", !cache.TryGet("cid:1", 1.0f, 0f, 0f, out _), null);
            check("biome cache: movement over 2 m misses", !cache.TryGet("cid:1", 0.5f, 2f, 0f, out _), null);
            cache.Store("cid:1", 0f, 0f, 0f, null);
            check("biome cache: unknown sample is memoized too", cache.TryGet("cid:1", 0.2f, 0f, 0f, out string unknown) && unknown == null, null);
            cache.Reset();
            check("biome cache: reset clears the sample", !cache.TryGet("cid:1", 0.2f, 0f, 0f, out _), null);
        }
    }
}
