using System.Collections.Generic;
using System.Globalization;
using Companions;
using UnityEngine;

namespace MartinBridge
{
	/// <summary>
	/// Main-thread state capture. Only public OCRS/vanilla APIs plus ZDO reads.
	/// ZDO key strings are recomputed here because the mod's hash fields are internal.
	/// Known limitation: ZDO.GetInt cannot distinguish a missing key from 0 — mode 0 is
	/// reported as "0 (Follow)" and this ambiguity is documented in STAGE_A0_REPORT.md.
	/// </summary>
	public static class StateProbe
	{
		// Key strings verified in OCRS sources: CompanionSetup.cs:31,33,70 / CompanionManager.cs:135.
		private static readonly int CompanionIdHash = "HC_CompanionId".GetStableHashCode();
		private static readonly int NameHash = "HC_Name".GetStableHashCode();
		private static readonly int OwnerHash = "HC_Owner".GetStableHashCode();
		private static readonly int ActionModeHash = "HC_ActionMode".GetStableHashCode();

		public static List<Candidate> CollectCandidates()
		{
			var list = new List<Candidate>();
			CompanionSetup[] all = Object.FindObjectsByType<CompanionSetup>(FindObjectsSortMode.None);
			Transform playerT = Player.m_localPlayer != null ? Player.m_localPlayer.transform : null;

			foreach (CompanionSetup setup in all)
			{
				if (setup == null)
				{
					continue;
				}

				ZDO zdo = setup.GetComponent<ZNetView>()?.GetZDO();
				Character ch = setup.GetComponent<Character>();
				list.Add(new Candidate
				{
					CompanionId = zdo != null ? zdo.GetString(CompanionIdHash, "") : "",
					Name = zdo != null ? zdo.GetString(NameHash, "") : "",
					Owner = zdo != null ? zdo.GetString(OwnerHash, "") : "",
					IsAlive = ch != null && !ch.IsDead(),
					DistanceToPlayer = playerT != null ? Vector3.Distance(playerT.position, setup.transform.position) : -1f
				});
			}

			return list;
		}

		public static string DescribeCandidate(Candidate c)
		{
			return "id=" + (string.IsNullOrEmpty(c.CompanionId) ? "<empty>" : c.CompanionId)
				+ " name='" + c.Name + "' owner=" + (string.IsNullOrEmpty(c.Owner) ? "<empty=local>" : c.Owner)
				+ " alive=" + c.IsAlive + " d=" + c.DistanceToPlayer.ToString("F1", CultureInfo.InvariantCulture) + "m";
		}

		public static StateSnapshot TryCapture(CompanionSetup setup)
		{
			var s = new StateSnapshot();
			if (setup == null)
			{
				return s;
			}

			ZDO zdo = setup.GetComponent<ZNetView>()?.GetZDO();
			Character ch = setup.GetComponent<Character>();

			s.CompanionId = zdo != null ? zdo.GetString(CompanionIdHash, "") : "";
			s.Name = zdo != null ? zdo.GetString(NameHash, "") : "";
			s.Owner = zdo != null ? zdo.GetString(OwnerHash, "") : "";

			if (ch != null)
			{
				s.Alive = !ch.IsDead();
				s.HealthText = ch.GetHealth().ToString("F1", CultureInfo.InvariantCulture) + "/"
					+ ch.GetMaxHealth().ToString("F1", CultureInfo.InvariantCulture);
			}

			s.PositionText = "(" + setup.transform.position.x.ToString("F1", CultureInfo.InvariantCulture) + ", "
				+ setup.transform.position.y.ToString("F1", CultureInfo.InvariantCulture) + ", "
				+ setup.transform.position.z.ToString("F1", CultureInfo.InvariantCulture) + ")";

			if (zdo != null)
			{
				int mode = zdo.GetInt(ActionModeHash, 0);
				s.ModeText = mode.ToString(CultureInfo.InvariantCulture) + " (" + ModeNames.Describe(mode) + ")";
			}

			Transform playerT = Player.m_localPlayer != null ? Player.m_localPlayer.transform : null;
			if (playerT != null)
			{
				s.DistanceToPlayer = Vector3.Distance(playerT.position, setup.transform.position);
			}

			return s;
		}

		public static CompanionSetup FindById(string companionId)
		{
			if (string.IsNullOrEmpty(companionId))
			{
				return null;
			}

			foreach (CompanionSetup setup in Object.FindObjectsByType<CompanionSetup>(FindObjectsSortMode.None))
			{
				if (setup == null)
				{
					continue;
				}

				ZDO zdo = setup.GetComponent<ZNetView>()?.GetZDO();
				string id = zdo != null ? zdo.GetString(CompanionIdHash, "") : "";
				if (string.Equals(id, companionId, System.StringComparison.OrdinalIgnoreCase))
				{
					return setup;
				}
			}

			return null;
		}
	}

	/// <summary>Field values use "unknown" instead of fake 0/false when the source is missing (CODEX_FEASIBILITY.md §3).</summary>
	public sealed class StateSnapshot
	{
		public string CompanionId = "";
		public string Name = "";
		public string Owner = "";
		public bool Alive;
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
				+ " alive=" + Alive
				+ " d=" + DistanceToPlayer.ToString("F1", System.Globalization.CultureInfo.InvariantCulture) + "m";
		}
	}
}
