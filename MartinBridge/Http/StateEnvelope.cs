using System;
using System.Collections.Generic;
using System.Globalization;

namespace MartinBridge.Http
{
    /// <summary>
    /// The one place that assembles and serializes a complete <c>GET /v1/state</c>
    /// document. Pure (no Unity types), so the automatic checks drive exactly the
    /// production path — including the nested perception observation array inside
    /// <c>companion</c>, which a hand-written test payload would hide.
    /// </summary>
    public static class StateEnvelope
    {
        public const int MaxNameLength = 256;

        public static string Snapshot(
            SessionStamp stamp,
            string observedAtUtc,
            string bindingStatus,
            string bindingReason,
            string companionId,
            object player,
            object companion)
        {
            return JsonCodec.Encode(JsonCodec.Map(
                "api_version", "1",
                "observed_at_utc", observedAtUtc,
                "game_session", stamp.Active ? "active" : "none",
                "session_epoch", stamp.Epoch,
                "world_uid", stamp.Active ? stamp.World.ToString(CultureInfo.InvariantCulture) : null,
                "binding", JsonCodec.Map("status", bindingStatus, "reason", bindingReason, "companion_id", companionId),
                "player", player,
                "companion", companion));
        }

        /// <summary>
        /// Fallback document for a snapshot that could not be produced. Every
        /// situational block is null and the reason is explicit, so a consumer
        /// never reads a stale payload as current.
        /// </summary>
        public static string Unavailable(SessionStamp stamp)
        {
            return Snapshot(stamp, null, "invalid", "state_unavailable", null, null, null);
        }

        /// <summary>Local player block: own health and own biome only.</summary>
        public static Dictionary<string, object> Player(float health, float maxHealth, string biome)
        {
            return JsonCodec.Map("health", health, "max_health", maxHealth, "biome", biome);
        }

        /// <summary>Bound companion block, including its optional perception block.</summary>
        public static Dictionary<string, object> Companion(
            string name,
            bool alive,
            float health,
            float maxHealth,
            float x,
            float y,
            float z,
            int? modeCode,
            string modeName,
            float distanceToPlayerM,
            string biome,
            Dictionary<string, object> perception)
        {
            string boundedName = name != null && name.Length > MaxNameLength ? name.Substring(0, MaxNameLength) : name;
            return JsonCodec.Map(
                "name", boundedName,
                "alive", alive,
                "health", health,
                "max_health", maxHealth,
                "position", JsonCodec.Map("x", x, "y", y, "z", z),
                "mode_code", modeCode.HasValue ? (object)modeCode.Value : null,
                "mode_name", modeName,
                "distance_to_player_m", distanceToPlayerM,
                "biome", biome,
                "perception", perception);
        }
    }
}
