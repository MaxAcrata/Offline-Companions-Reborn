using System;
using System.Collections.Generic;
using System.Globalization;

namespace MartinBridge.Http
{
    // Pure A15 perception contract helpers. No Unity types: HTTP/main-thread
    // collectors may call this; TransportTests compiles it without the game.
    public static class PerceptionValues
    {
        public const string Contract = "a15_v1";
        public const float DefaultRadiusM = 50f;
        public const int MaxObservations = 16;
        public const float MaxHorizontalM = 100f;

        public static Dictionary<string, object> Unavailable(string reason)
        {
            return JsonCodec.Map(
                "status", "unavailable",
                "reason", reason,
                "observer_companion_id", null,
                "world_uid", null,
                "session_epoch", null,
                "observed_at_utc", null,
                "scan_radius_m", DefaultRadiusM,
                "truncated", false,
                "method", "bounded_character_scan+los_v1",
                "observations", new List<object>());
        }

        public static Dictionary<string, object> Unsupported()
        {
            return JsonCodec.Map(
                "status", "unsupported",
                "reason", "perception_unsupported",
                "observer_companion_id", null,
                "world_uid", null,
                "session_epoch", null,
                "observed_at_utc", null,
                "scan_radius_m", DefaultRadiusM,
                "truncated", false,
                "method", null,
                "observations", new List<object>());
        }

        public static string SpeciesCode(string prefabOrName)
        {
            string canonical = CanonicalPrefabName(prefabOrName);
            if (string.IsNullOrEmpty(canonical)) return "unknown";
            // Explicit non-creature mark (furniture/pieces), never a species.
            if (IsNonCreature(canonical)) return NonCreature;
            // Exact audited vanilla prefab names only — no substring/display guesses.
            // Beyond Boar/Troll/Greyling/Neck, names were observed in the
            // MartinBridge.A15 "species map" diagnostics (BepInEx log 2026-11-27).
            // Skeleton/Hare seen live 2026-12-11.
            if (canonical == "Boar") return "boar";
            if (canonical == "Troll") return "troll";
            if (canonical == "Greyling") return "greyling";
            if (canonical == "Neck") return "neck";
            if (canonical == "Wolf") return "wolf";
            if (canonical == "Bjorn") return "bear";
            if (canonical == "Deer") return "deer";
            if (canonical == "Greydwarf") return "greydwarf";
            if (canonical == "Greydwarf_Shaman") return "greydwarf_shaman";
            if (canonical == "Greydwarf_Elite") return "greydwarf_elite";
            if (canonical == "Lox") return "lox";
            if (canonical == "Deathsquito") return "deathsquito";
            if (canonical == "Ghost") return "ghost";
            if (canonical == "Serpent") return "serpent";
            if (canonical == "Blob") return "blob";
            if (canonical == "Wraith") return "wraith";
            if (canonical == "Skeleton") return "skeleton";
            if (canonical == "Hare") return "hare";
            return "unknown";
        }

        /// <summary>
        /// Species code published for known non-creatures (pieces/furniture).
        /// Distinct from "unknown" so consumers can tell props from unidentified fauna.
        /// </summary>
        public const string NonCreature = "non_creature";

        /// <summary>
        /// True for prefabs that are game pieces / props, never fauna.
        /// Exact match plus the Valheim piece_ prefix (piece_TrainingDummy etc.).
        /// </summary>
        public static bool IsNonCreature(string prefabOrName)
        {
            string canonical = CanonicalPrefabName(prefabOrName);
            if (string.IsNullOrEmpty(canonical)) return false;
            if (canonical == "piece_TrainingDummy") return true;
            // All build pieces share the piece_ prefix and are not creatures.
            return canonical.StartsWith("piece_", StringComparison.Ordinal);
        }

        // Mirrors this build's Utils.GetPrefabName: truncate at first '(' or ' '.
        // Verified: assembly_utils Utils.extraCharacters = { '(', ' ' }.
        public static string CanonicalPrefabName(string name)
        {
            if (string.IsNullOrEmpty(name)) return null;
            int cut = name.IndexOfAny(new char[] { '(', ' ' });
            if (cut >= 0) return name.Remove(cut);
            return name;
        }

        public static bool FiniteNonNegative(float v) => !float.IsNaN(v) && !float.IsInfinity(v) && v >= 0f;

        public static bool HorizontalInBounds(float dx, float dz)
        {
            if (!FiniteNonNegative(Math.Abs(dx)) || !FiniteNonNegative(Math.Abs(dz))) return false;
            return Math.Abs(dx) <= MaxHorizontalM && Math.Abs(dz) <= MaxHorizontalM;
        }

        // Bounded copy for one observation. Returns null when identity/geometry invalid.
        // Optional enrichment (MARTIN-PERCEPTION-AUDIO-01 B-ii) is explicit and
        // nullable: a missing/unsupported value is published as null (UNKNOWN),
        // never clamped or invented. ``stars`` mirrors ``rawLevel`` once, via the
        // documented raw 1/2/3 -> displayed 0/1/2 mapping (StarsFromRawLevel);
        // consumers that enforce catalog rules re-derive from raw_level.
        public static Dictionary<string, object> Observation(
            string id,
            string speciesCode,
            bool alive,
            bool? visible,
            bool? hostile,
            float distanceM,
            float dx,
            float dz,
            int? rawLevel = null,
            float? health = null,
            float? maxHealth = null,
            bool? alerted = null)
        {
            if (string.IsNullOrEmpty(id) || id.Length > 128) return null;
            // Shape check instead of a value whitelist: whitelisting silently dropped
            // valid SpeciesCode outputs (greyling/neck and every future code).
            if (string.IsNullOrEmpty(speciesCode) || speciesCode.Length > 32) return null;
            foreach (char ch in speciesCode)
            {
                if (!char.IsLower(ch) && ch != '_') return null;
            }
            if (!FiniteNonNegative(distanceM) || distanceM > MaxHorizontalM) return null;
            if (!HorizontalInBounds(dx, dz)) return null;
            object hp = health.HasValue && FiniteNonNegative(health.Value) ? (object)health.Value : null;
            object maxHp = maxHealth.HasValue && FiniteNonNegative(maxHealth.Value) ? (object)maxHealth.Value : null;
            return JsonCodec.Map(
                "id", id,
                "species_code", speciesCode,
                "alive", alive,
                "visible", visible,
                "hostile", hostile,
                "distance_m", distanceM,
                "dx", dx,
                "dz", dz,
                "raw_level", rawLevel.HasValue ? (object)rawLevel.Value : null,
                "stars", StarsFromRawLevel(rawLevel),
                "health", hp,
                "max_health", maxHp,
                "alerted", alerted.HasValue ? (object)alerted.Value : null);
        }

        // Raw Character.GetLevel -> displayed stars, computed exactly once here.
        // Verified raw levels 1/2/3 map to 0/1/2; anything else (0, negatives,
        // nonstandard modded values) is UNKNOWN (null), never clamped.
        public static int? StarsFromRawLevel(int? rawLevel)
        {
            if (!rawLevel.HasValue) return null;
            int raw = rawLevel.Value;
            if (raw < 1 || raw > 3) return null;
            return raw - 1;
        }

        public static Dictionary<string, object> Available(
            string observerId,
            string worldUid,
            int sessionEpoch,
            string observedAtUtc,
            float radiusM,
            bool truncated,
            List<Dictionary<string, object>> observations)
        {
            var list = new List<object>();
            if (observations != null)
            {
                foreach (var obs in observations)
                {
                    if (list.Count >= MaxObservations) break;
                    if (obs != null) list.Add(obs);
                }
            }
            bool cut = truncated || (observations != null && observations.Count > MaxObservations);
            string status = cut ? "partial" : "available";
            if (string.IsNullOrEmpty(observerId) || string.IsNullOrEmpty(worldUid) || string.IsNullOrEmpty(observedAtUtc))
                return Unavailable("missing_provenance");
            if (sessionEpoch < 0) return Unavailable("bad_epoch");
            if (!FiniteNonNegative(radiusM) || radiusM > MaxHorizontalM) radiusM = DefaultRadiusM;
            return JsonCodec.Map(
                "status", status,
                "reason", null,
                "observer_companion_id", observerId,
                "world_uid", worldUid,
                "session_epoch", sessionEpoch,
                "observed_at_utc", observedAtUtc,
                "scan_radius_m", radiusM,
                "truncated", cut,
                "method", "bounded_character_scan+los_v1",
                "observations", list);
        }

        public static string Invariant(float v) =>
            v.ToString("0.###", CultureInfo.InvariantCulture);
    }
}
