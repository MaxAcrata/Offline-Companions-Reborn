using System;

namespace MartinBridge.Http
{
    /// <summary>
    /// Canonical biome identifiers shared by the bridge and the AI context contract.
    /// Pure string mapping only (no Unity/game types) so TransportTests compiles it.
    /// Unknown, empty, "None" and combined flag values ("Meadows, BlackForest") all
    /// yield null: the bridge reports a biome only when the game API returns one
    /// single confirmed biome, and never infers one from coordinates or neighbours.
    /// </summary>
    public static class BiomeValues
    {
        public const string Meadows = "Meadows";
        public const string BlackForest = "BlackForest";
        public const string Swamp = "Swamp";
        public const string Mountain = "Mountain";
        public const string Plains = "Plains";
        public const string Mistlands = "Mistlands";
        public const string Ashlands = "Ashlands";
        public const string Ocean = "Ocean";
        public const string DeepNorth = "DeepNorth";

        /// <summary>Accepted identifiers, alphabetical-free fixed order for docs/tests.</summary>
        public static readonly string[] Identifiers =
        {
            Meadows, BlackForest, Swamp, Mountain, Plains, Mistlands, Ashlands, Ocean, DeepNorth
        };

        /// <summary>Heightmap.Biome.ToString() -> canonical identifier, or null.</summary>
        public static string Canonical(string raw)
        {
            string key = Normalize(raw);
            switch (key)
            {
                case "meadows": return Meadows;
                case "blackforest": return BlackForest;
                case "swamp": return Swamp;
                case "mountain": return Mountain;
                case "plains": return Plains;
                case "mistlands": return Mistlands;
                // Game enum member is AshLands; the contract identifier is Ashlands.
                case "ashlands": return Ashlands;
                case "ocean": return Ocean;
                case "deepnorth": return DeepNorth;
                default: return null;
            }
        }

        public static bool IsKnown(string identifier)
        {
            if (identifier == null) return false;
            foreach (string known in Identifiers)
            {
                if (string.Equals(known, identifier, StringComparison.Ordinal)) return true;
            }
            return false;
        }

        // Case/space/underscore insensitive: "BlackForest", "black forest", "Black_Forest"
        // all map to the same key. Combined flags keep their comma and therefore miss.
        private static string Normalize(string value)
        {
            if (string.IsNullOrEmpty(value)) return "";
            var builder = new System.Text.StringBuilder(value.Length);
            foreach (char c in value)
            {
                if (c == ' ' || c == '_' || c == '-') continue;
                builder.Append(char.ToLowerInvariant(c));
            }
            return builder.ToString();
        }
    }
}
