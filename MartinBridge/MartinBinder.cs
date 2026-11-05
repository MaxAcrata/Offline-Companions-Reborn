using System;
using System.Collections.Generic;
using System.Text;

namespace MartinBridge
{
	/// <summary>One loaded companion instance as seen by the state probe (plain data, no Unity types).</summary>
	public sealed class Candidate
	{
		public string CompanionId = "";
		public string Name = "";
		public string Owner = "";
		public bool IsAlive = true;
		public float DistanceToPlayer = -1f;
	}

	/// <summary>
	/// Explicit resolver outcomes (CODEX_FEASIBILITY.md §2). Never substitute a nearest look-alike:
	/// ambiguity, absence and dead companions are distinct states and all refuse commands.
	/// </summary>
	public enum BindState
	{
		/// <summary>No candidate with the expected name is loaded.</summary>
		NotLoaded,

		/// <summary>Name matched but HC_CompanionId is still empty (lazy assignment) — retry later.</summary>
		NameMatchWithoutId,

		/// <summary>More than one owned candidate with the expected name — refuse commands.</summary>
		Ambiguous,

		/// <summary>Name matched but every match belongs to another player.</summary>
		OwnerMismatch,

		/// <summary>The (bound or matched) companion is dead — refuse commands, keep id for resurrect.</summary>
		Dead,

		/// <summary>Previously bound permanent id is no longer present among loaded companions.</summary>
		BoundMissing,

		/// <summary>Exactly one match with a permanent id — commands allowed.</summary>
		Bound
	}

	public sealed class BindResult
	{
		public BindState State;
		public string CompanionId = "";
		public string Detail = "";
	}

	/// <summary>
	/// Pure binding logic. Identity is the permanent ZDO string HC_CompanionId; the name is used
	/// only for the initial pick (CODEX_FEASIBILITY.md §2: name never proves uniqueness).
	/// Owner rule mirrors OCRS: HC_Owner stores GetPlayerID().ToString(), empty owner = local player
	/// (src/Companions/AI/MHR_Owner.cs:56).
	/// </summary>
	public static class MartinBinder
	{
		public static BindResult Evaluate(
			IReadOnlyList<Candidate> candidates,
			string boundCompanionId,
			string expectedName,
			string localOwnerId)
		{
			if (candidates == null)
			{
				candidates = Array.Empty<Candidate>();
			}

			expectedName = (expectedName ?? "").Trim();
			boundCompanionId = (boundCompanionId ?? "").Trim();
			localOwnerId = (localOwnerId ?? "").Trim();

			// 1) Already bound: re-find by permanent id only.
			if (boundCompanionId.Length > 0)
			{
				Candidate bound = FindById(candidates, boundCompanionId);
				if (bound == null)
				{
					return new BindResult
					{
						State = BindState.BoundMissing,
						CompanionId = "",
						Detail = "bound id not present among loaded companions: " + boundCompanionId
					};
				}

				if (!bound.IsAlive)
				{
					return new BindResult
					{
						State = BindState.Dead,
						CompanionId = boundCompanionId,
						Detail = "bound companion is dead (id kept for resurrect)"
					};
				}

				return new BindResult { State = BindState.Bound, CompanionId = boundCompanionId, Detail = "bound id re-found" };
			}

			// 2) Initial selection by name — name is a hint, not an identity.
			var nameMatches = new List<Candidate>();
			foreach (Candidate c in candidates)
			{
				if (string.Equals((c.Name ?? "").Trim(), expectedName, StringComparison.OrdinalIgnoreCase))
				{
					nameMatches.Add(c);
				}
			}

			if (nameMatches.Count == 0)
			{
				return new BindResult
				{
					State = BindState.NotLoaded,
					Detail = "no candidate named '" + expectedName + "' among " + candidates.Count + " loaded"
				};
			}

			var owned = new List<Candidate>();
			foreach (Candidate c in nameMatches)
			{
				string owner = (c.Owner ?? "").Trim();
				if (owner.Length == 0 || string.Equals(owner, localOwnerId, StringComparison.Ordinal))
				{
					owned.Add(c);
				}
			}

			if (owned.Count == 0)
			{
				return new BindResult
				{
					State = BindState.OwnerMismatch,
					Detail = "name matched " + nameMatches.Count + " candidate(s) but none owned by '" + localOwnerId + "'"
				};
			}

			if (owned.Count > 1)
			{
				var sb = new StringBuilder("multiple owned candidates named '" + expectedName + "': ");
				foreach (Candidate c in owned)
				{
					sb.Append('[').Append(string.IsNullOrEmpty(c.CompanionId) ? "no-id" : c.CompanionId)
						.Append(" d=").Append(c.DistanceToPlayer.ToString("F1")).Append("m] ");
				}

				return new BindResult { State = BindState.Ambiguous, Detail = sb.ToString().TrimEnd() };
			}

			Candidate pick = owned[0];
			if (string.IsNullOrEmpty(pick.CompanionId))
			{
				return new BindResult
				{
					State = BindState.NameMatchWithoutId,
					Detail = "name matched but HC_CompanionId not assigned yet (lazy assignment)"
				};
			}

			if (!pick.IsAlive)
			{
				return new BindResult
				{
					State = BindState.Dead,
					CompanionId = pick.CompanionId,
					Detail = "matched companion is dead"
				};
			}

			return new BindResult
			{
				State = BindState.Bound,
				CompanionId = pick.CompanionId,
				Detail = "bound by name to permanent id"
			};
		}

		private static Candidate FindById(IReadOnlyList<Candidate> candidates, string companionId)
		{
			foreach (Candidate c in candidates)
			{
				if (string.Equals((c.CompanionId ?? "").Trim(), companionId, StringComparison.OrdinalIgnoreCase))
				{
					return c;
				}
			}

			return null;
		}
	}
}
