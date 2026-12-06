using System;
using MartinBridge.Http;
using UnityEngine;

namespace MartinBridge
{
	/// <summary>
	/// Main-thread biome read for the local player and the bound companion.
	/// Uses the confirmed game API OCRS itself uses for its biome speech tags
	/// (WorldGenerator.instance.GetBiome), never coordinate heuristics.
	///
	/// Cost control (see <see cref="BiomeCache"/>): one cached sample per entity,
	/// re-read when the sample is older than one second OR when the entity moved
	/// more than two metres since it was taken. A stationary companion therefore
	/// costs at most one query per second; a moving one costs one query per
	/// publication.
	/// Missing generator / inactive world yields null (UNKNOWN), never a guess.
	/// </summary>
	public static class BiomeProbe
	{
		private static readonly BiomeCache PlayerCache = new BiomeCache();
		private static readonly BiomeCache CompanionCache = new BiomeCache();

		public static void Reset()
		{
			PlayerCache.Reset();
			CompanionCache.Reset();
		}

		public static string ForPlayer(Vector3 position)
		{
			return Read(PlayerCache, "local_player", position);
		}

		/// <summary>
		/// Bound companion biome. ``entityKey`` must identify the instance, not
		/// the role, so a new binding never reuses the old companion's sample.
		/// </summary>
		public static string ForCompanion(string entityKey, Vector3 position)
		{
			return Read(CompanionCache, entityKey, position);
		}

		/// <summary>Uncached single read; exposed for tests/diagnostics.</summary>
		public static string Describe(Vector3 position)
		{
			try
			{
				WorldGenerator generator = WorldGenerator.instance;
				if (generator == null)
				{
					return null;
				}

				return BiomeValues.Canonical(generator.GetBiome(position).ToString());
			}
			catch (Exception)
			{
				// A disappearing world/generator must never break snapshot publication.
				return null;
			}
		}

		private static string Read(BiomeCache cache, string entityKey, Vector3 position)
		{
			float now = Time.unscaledTime;
			if (cache.TryGet(entityKey, now, position.x, position.z, out string cached))
			{
				return cached;
			}

			string value = Describe(position);
			cache.Store(entityKey, now, position.x, position.z, value);
			return value;
		}
	}
}
