using System.Collections.Generic;
using System.Globalization;
using Companions;
using UnityEngine;

namespace MartinBridge
{
	/// <summary>
	/// Main-thread state capture with a bounded companion cache (CODEX_STAGE_A0_REVIEW.md §6):
	/// FindObjectsByType runs only inside RefreshCache(); the plugin drives it via RefreshGate.
	/// Only public OCRS/vanilla APIs plus ZDO reads. ZDO key strings are recomputed here because
	/// the mod's hash fields are internal. Missing HC_ActionMode is reported as "unknown"
	/// (sentinel default), never as a fake 0 (CODEX §3 / review note on the snapshot).
	/// </summary>
	public static class StateProbe
	{
		// Key strings verified in OCRS sources: CompanionSetup.cs:31,33,70 / CompanionManager.cs:135.
		private static readonly int CompanionIdHash = "HC_CompanionId".GetStableHashCode();
		private static readonly int NameHash = "HC_Name".GetStableHashCode();
		private static readonly int OwnerHash = "HC_Owner".GetStableHashCode();
		private static readonly int ActionModeHash = "HC_ActionMode".GetStableHashCode();

		/// <summary>Sentinel: ZDO.GetInt default when the mode key is absent.</summary>
		public const int ModeUnknown = int.MinValue;

		private sealed class Entry
		{
			public CompanionSetup Setup;
			public Candidate Data;
		}

		private static List<Entry> _cache = new List<Entry>();

		public static int CacheCount => _cache.Count;

		public static void ClearCache()
		{
			_cache = new List<Entry>();
		}

		/// <summary>Cache lookup by Unity object identity (instance id) — never by name, never by HC_CompanionId alone.</summary>
		public static CompanionSetup FindByInstanceId(int instanceId)
		{
			foreach (Entry e in _cache)
			{
				if (e.Setup != null && e.Setup.GetInstanceID() == instanceId)
				{
					return e.Setup;
				}
			}

			return null;
		}

		/// <summary>The ONLY place that performs the global search.</summary>
		public static void RefreshCache()
		{
			var next = new List<Entry>();
			Transform playerT = Player.m_localPlayer != null ? Player.m_localPlayer.transform : null;

			foreach (CompanionSetup setup in Object.FindObjectsByType<CompanionSetup>(FindObjectsSortMode.None))
			{
				if (setup == null)
				{
					continue;
				}

				next.Add(new Entry { Setup = setup, Data = BuildCandidate(setup, playerT) });
			}

			_cache = next;
		}

		public static List<Candidate> CachedCandidates()
		{
			var list = new List<Candidate>(_cache.Count);
			foreach (Entry e in _cache)
			{
				if (e.Setup != null) // Unity fake-null check: destroyed objects drop out
				{
					list.Add(e.Data);
				}
			}

			return list;
		}

		/// <summary>Cache lookup by permanent id (no global search). Returns every match so callers can detect duplicates.</summary>
		public static List<CompanionSetup> FindByIdInCache(string companionId)
		{
			var list = new List<CompanionSetup>();
			if (string.IsNullOrEmpty(companionId))
			{
				return list;
			}

			foreach (Entry e in _cache)
			{
				if (e.Setup == null)
				{
					continue;
				}

				if (string.Equals(e.Data.CompanionId, companionId, System.StringComparison.OrdinalIgnoreCase))
				{
					list.Add(e.Setup);
				}
			}

			return list;
		}

		public static Candidate BuildCandidate(CompanionSetup setup, Transform playerT)
		{
			var c = new Candidate();
			if (setup == null)
			{
				c.IsValid = false;
				c.IsAlive = false;
				return c;
			}

			ZNetView nview = setup.GetComponent<ZNetView>();
			ZDO zdo = nview != null ? nview.GetZDO() : null;
			Character ch = setup.GetComponent<Character>();

			c.CompanionId = zdo != null ? zdo.GetString(CompanionIdHash, "") : "";
			c.Name = zdo != null ? zdo.GetString(NameHash, "") : "";
			c.Owner = zdo != null ? zdo.GetString(OwnerHash, "") : "";
			c.IsValid = zdo != null && nview.IsValid() && ch != null;
			c.IsAlive = c.IsValid && !ch.IsDead();
			c.DistanceToPlayer = playerT != null ? Vector3.Distance(playerT.position, setup.transform.position) : -1f;
			return c;
		}

		/// <summary>Refresh one candidate's data in place (cheap, no global search).</summary>
		public static void RefreshCandidateInCache(CompanionSetup setup)
		{
			Transform playerT = Player.m_localPlayer != null ? Player.m_localPlayer.transform : null;
			Candidate data = BuildCandidate(setup, playerT);
			foreach (Entry e in _cache)
			{
				if (e.Setup == setup)
				{
					e.Data = data;
					return;
				}
			}
		}

		/// <summary>Instance-level ZDO identity (public ZDO.m_uid) — distinguishes instances that share HC_CompanionId.</summary>
		public static string GetZdoId(CompanionSetup setup)
		{
			if (setup == null)
			{
				return "";
			}

			ZNetView nview = setup.GetComponent<ZNetView>();
			ZDO zdo = nview != null ? nview.GetZDO() : null;
			return zdo != null ? zdo.m_uid.ToString() : "";
		}

		/// <summary>
		/// Re-validates a concrete instance right before/while a command runs (CODEX §3):
		/// validity, liveness and owner are re-read from ZDO, never taken from a stale snapshot.
		/// </summary>
		public static bool ValidateForCommand(CompanionSetup setup, string localOwnerId, out string problem)
		{
			Transform playerT = Player.m_localPlayer != null ? Player.m_localPlayer.transform : null;
			Candidate c = BuildCandidate(setup, playerT);
			if (!c.IsValid)
			{
				problem = "instance invalid (no ZDO / invalid ZNetView / no Character)";
				return false;
			}

			if (!c.IsAlive)
			{
				problem = "companion is dead";
				return false;
			}

			string owner = (c.Owner ?? "").Trim();
			string local = (localOwnerId ?? "").Trim();
			if (!(owner.Length == 0 || string.Equals(owner, local, System.StringComparison.Ordinal)))
			{
				problem = "owner mismatch: '" + owner + "' != local '" + local + "'";
				return false;
			}

			problem = "";
			return true;
		}

		public static string DescribeCandidate(Candidate c)
		{
			return "id=" + (string.IsNullOrEmpty(c.CompanionId) ? "<empty>" : c.CompanionId)
				+ " name='" + c.Name + "' owner=" + (string.IsNullOrEmpty(c.Owner) ? "<empty=local>" : c.Owner)
				+ " valid=" + c.IsValid + " alive=" + c.IsAlive
				+ " d=" + c.DistanceToPlayer.ToString("F1", CultureInfo.InvariantCulture) + "m";
		}

		public static StateSnapshot TryCapture(CompanionSetup setup)
		{
			var s = new StateSnapshot();
			if (setup == null)
			{
				return s;
			}

			ZNetView nview = setup.GetComponent<ZNetView>();
			ZDO zdo = nview != null ? nview.GetZDO() : null;
			Character ch = setup.GetComponent<Character>();

			s.CompanionId = zdo != null ? zdo.GetString(CompanionIdHash, "") : "";
			s.Name = zdo != null ? zdo.GetString(NameHash, "") : "";
			s.Owner = zdo != null ? zdo.GetString(OwnerHash, "") : "";

			if (ch != null)
			{
				s.Alive = !ch.IsDead();
				s.AliveKnown = true;
				s.HealthText = ch.GetHealth().ToString("F1", CultureInfo.InvariantCulture) + "/"
					+ ch.GetMaxHealth().ToString("F1", CultureInfo.InvariantCulture);
			}
			else
			{
				s.AliveKnown = false;
			}

			s.PositionText = "(" + setup.transform.position.x.ToString("F1", CultureInfo.InvariantCulture) + ", "
				+ setup.transform.position.y.ToString("F1", CultureInfo.InvariantCulture) + ", "
				+ setup.transform.position.z.ToString("F1", CultureInfo.InvariantCulture) + ")";

			if (zdo != null)
			{
				int mode = zdo.GetInt(ActionModeHash, ModeUnknown);
				s.ModeText = mode == ModeUnknown
					? "unknown (key absent)"
					: mode.ToString(CultureInfo.InvariantCulture) + " (" + ModeNames.Describe(mode) + ")";
			}

			Transform playerT = Player.m_localPlayer != null ? Player.m_localPlayer.transform : null;
			if (playerT != null)
			{
				s.DistanceToPlayer = Vector3.Distance(playerT.position, setup.transform.position);
			}

			return s;
		}
	}

	/// <summary>Field values use "unknown" instead of fake 0/false when the source is missing.</summary>
	public sealed class StateSnapshot
	{
		public string CompanionId = "";
		public string Name = "";
		public string Owner = "";
		public bool Alive;
		public bool AliveKnown;
		public string HealthText = "unknown";
		public string PositionText = "unknown";
		public string ModeText = "unknown";
		public float DistanceToPlayer = -1f;

		public string ToLogLine()
		{
			return "id=" + (string.IsNullOrEmpty(CompanionId) ? "<empty>" : CompanionId)
				+ " name='" + Name + "'"
				+ " hp=" + HealthText
				+ " pos=" + PositionText
				+ " mode=" + ModeText
				+ " alive=" + (AliveKnown ? Alive.ToString() : "unknown")
				+ " d=" + DistanceToPlayer.ToString("F1", CultureInfo.InvariantCulture) + "m";
		}
	}
}
