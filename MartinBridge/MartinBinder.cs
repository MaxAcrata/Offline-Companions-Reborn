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

		/// <summary>Instance validity: ZDO present, ZNetView valid, Character present.</summary>
		public bool IsValid = true;

		/// <summary>Confirmed alive. Only meaningful when IsValid; a missing Character is NOT "dead".</summary>
		public bool IsAlive = true;

		public float DistanceToPlayer = -1f;
	}

	/// <summary>
	/// Explicit resolver outcomes (CODEX_STAGE_A0_REVIEW.md §1-§2). Identity is the permanent
	/// HC_CompanionId; name matching is only the initial pick and NEVER a re-bind after an
	/// established binding was lost. Ambiguity, absence and dead companions refuse commands.
	/// </summary>
	public enum BindState
	{
		/// <summary>No candidate with the expected name is loaded (initial pick allowed).</summary>
		NotLoaded,

		/// <summary>Binding lost/reset — name matching disabled until explicit reset.</summary>
		AwaitingExplicitBind,

		/// <summary>Name matched but HC_CompanionId is still empty (lazy assignment) — retry later.</summary>
		NameMatchWithoutId,

		/// <summary>More than one owned candidate with the expected name at initial pick — refuse.</summary>
		Ambiguous,

		/// <summary>Owner is neither local nor empty — refuse.</summary>
		OwnerMismatch,

		/// <summary>The companion is dead — refuse commands, keep id (resurrect preserves it).</summary>
		Dead,

		/// <summary>Sticky bound id, instance not loaded right now — keep id, refuse, never name-rebind.</summary>
		InstanceUnloaded,

		/// <summary>Several instances share the bound id — refuse (stale-copy window, see MHR_Roster).</summary>
		DuplicateId,

		/// <summary>Bound instance present but invalid (no ZDO / invalid ZNetView / no Character) — refuse.</summary>
		InstanceInvalid,

		/// <summary>Exactly one valid, alive, owned match — commands allowed.</summary>
		Bound
	}

	public sealed class BindResult
	{
		public BindState State;

		/// <summary>Permanent id to retain (sticky across unload / death); empty for initial-pick failures.</summary>
		public string CompanionId = "";

		public string Detail = "";

		public bool AllowsCommands => State == BindState.Bound;

		/// <summary>True when the permanent id must stay latched (never auto-rebind by name).</summary>
		public bool RetainId =>
			State == BindState.Bound
			|| State == BindState.Dead
			|| State == BindState.InstanceUnloaded
			|| State == BindState.DuplicateId
			|| State == BindState.OwnerMismatch
			|| State == BindState.InstanceInvalid;
	}

	/// <summary>
	/// Pure binding logic. Owner rule mirrors OCRS: HC_Owner stores GetPlayerID().ToString(),
	/// empty owner = local player (src/Companions/AI/MHR_Owner.cs:56).
	/// </summary>
	public static class MartinBinder
	{
		public static BindResult Evaluate(
			IReadOnlyList<Candidate> candidates,
			string boundCompanionId,
			string expectedName,
			string localOwnerId,
			bool allowNameBind)
		{
			if (candidates == null)
			{
				candidates = Array.Empty<Candidate>();
			}

			expectedName = (expectedName ?? "").Trim();
			boundCompanionId = (boundCompanionId ?? "").Trim();
			localOwnerId = (localOwnerId ?? "").Trim();

			// 1) Sticky binding: resolve by permanent id only, with full re-validation.
			if (boundCompanionId.Length > 0)
			{
				return EvaluateBound(candidates, boundCompanionId, localOwnerId);
			}

			// 2) Name matching only for the initial pick — and only while allowed.
			if (!allowNameBind)
			{
				return new BindResult
				{
					State = BindState.AwaitingExplicitBind,
					Detail = "name matching disabled — explicit reset required to bind again"
				};
			}

			return EvaluateByName(candidates, expectedName, localOwnerId);
		}

		private static BindResult EvaluateBound(IReadOnlyList<Candidate> candidates, string boundId, string localOwnerId)
		{
			var matches = new List<Candidate>();
			foreach (Candidate c in candidates)
			{
				if (string.Equals((c.CompanionId ?? "").Trim(), boundId, StringComparison.OrdinalIgnoreCase))
				{
					matches.Add(c);
				}
			}

			if (matches.Count == 0)
			{
				return new BindResult
				{
					State = BindState.InstanceUnloaded,
					CompanionId = boundId,
					Detail = "bound id not loaded right now (unload/zoning) — id kept, commands refused"
				};
			}

			if (matches.Count > 1)
			{
				var sb = new StringBuilder("DUPLICATE instances for bound id " + boundId + ": ");
				foreach (Candidate c in matches)
				{
					sb.Append("[valid=").Append(c.IsValid).Append(" alive=").Append(c.IsAlive).Append(" d=")
						.Append(c.DistanceToPlayer.ToString("F1")).Append("m] ");
				}

				return new BindResult
				{
					State = BindState.DuplicateId,
					CompanionId = boundId,
					Detail = sb.ToString().TrimEnd()
				};
			}

			Candidate m = matches[0];
			if (!m.IsValid)
			{
				return new BindResult
				{
					State = BindState.InstanceInvalid,
					CompanionId = boundId,
					Detail = "bound instance invalid (no ZDO / invalid ZNetView / no Character)"
				};
			}

			if (!OwnerOk(m, localOwnerId))
			{
				return new BindResult
				{
					State = BindState.OwnerMismatch,
					CompanionId = boundId,
					Detail = "bound id owner is '" + (m.Owner ?? "") + "', expected local '" + localOwnerId + "' (or empty)"
				};
			}

			if (!m.IsAlive)
			{
				return new BindResult
				{
					State = BindState.Dead,
					CompanionId = boundId,
					Detail = "bound companion is dead (id kept; resurrect preserves HC_CompanionId)"
				};
			}

			return new BindResult
			{
				State = BindState.Bound,
				CompanionId = boundId,
				Detail = "bound id re-validated (owner, uniqueness, alive, valid)"
			};
		}

		private static BindResult EvaluateByName(IReadOnlyList<Candidate> candidates, string expectedName, string localOwnerId)
		{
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
				if (OwnerOk(c, localOwnerId))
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

			if (!pick.IsValid)
			{
				return new BindResult
				{
					State = BindState.InstanceInvalid,
					CompanionId = pick.CompanionId,
					Detail = "name matched but instance invalid"
				};
			}

			if (!pick.IsAlive)
			{
				return new BindResult
				{
					State = BindState.Dead,
					CompanionId = pick.CompanionId,
					Detail = "name matched but companion is dead (id kept for resurrect)"
				};
			}

			return new BindResult
			{
				State = BindState.Bound,
				CompanionId = pick.CompanionId,
				Detail = "bound by name to permanent id (initial pick)"
			};
		}

		private static bool OwnerOk(Candidate c, string localOwnerId)
		{
			string owner = (c.Owner ?? "").Trim();
			return owner.Length == 0 || string.Equals(owner, localOwnerId, StringComparison.Ordinal);
		}
	}
}
