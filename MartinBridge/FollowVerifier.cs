using System;

namespace MartinBridge
{
	/// <summary>
	/// Honest observation levels for the follow command. There is NO success status:
	/// GetFollowTarget() only proves that the locally set target is still stored in the
	/// controller field, never AI follow execution. Levels:
	/// FollowTargetSet — the call was made (local fact);
	/// MovementObserved — the NPC moved at all (observation);
	/// ApproachObserved — the NPC's OWN movement approaches the player (player's approach
	///                    subtracted) AND uniqueness was freshly verified (A4-1);
	/// Indeterminate — approach evidence exists but uniqueness is NOT fresh; the current
	///                 state says so explicitly (history is kept in HighestObservation);
	/// NotConfirmed — terminal: the window expired; follow execution is NOT proven;
	/// Aborted — terminal: observation cancelled (the in-game action is NOT undone).
	/// </summary>
	public enum FollowStatus
	{
		FollowTargetSet,
		MovementObserved,
		ApproachObserved,
		Indeterminate,
		NotConfirmed,
		Aborted
	}

	/// <summary>Per-tick facts collected by the plugin (pure data, no Unity types).</summary>
	public sealed class VerifyGuard
	{
		public int SessionEpoch;
		public long WorldUid;
		public bool InSession;

		public int NpcInstanceId;
		public string NpcZdoId;
		public string CompanionId;
		public bool OwnerOk;
		public bool InstanceValid;
		public bool InstanceAlive;
		public int DuplicateCount;

		/// <summary>
		/// True only when instance identity and duplicates were recomputed from a cache scan
		/// in the current frame. A stale DuplicateCount is NEVER treated as fresh (R3-2).
		/// </summary>
		public bool UniquenessFresh;

		public int PlayerInstanceId;
		public string PlayerId;
		public bool PlayerAlive;

		/// <summary>Local fact only: engine's GetFollowTarget() == the target we set. NOT execution.</summary>
		public bool FollowTargetHeld;

		public float DistNow;
		public float NpcDisplacement;
		public float NpcMovementTowardPlayer;
		public float PlayerDisplacement;
		public float ElapsedS;
	}

	/// <summary>
	/// Follow-observation record pinned to a concrete command, NPC instance (Unity identity +
	/// ZDOID), player instance and game session. Timeout is checked BEFORE any evidence.
	/// Terminal outcomes are only NotConfirmed and Aborted — success is never returned.
	/// </summary>
	public sealed class FollowVerifier
	{
		private readonly float _distAtCall;
		private readonly float _windowS;
		private readonly float _movementMinM;
		private readonly float _requiredClosing;

		public string CommandId { get; }
		public string CompanionId { get; }

		public int PinnedNpcInstanceId { get; }
		public string PinnedNpcZdoId { get; }
		public int PinnedPlayerInstanceId { get; }

		public long WorldUid { get; }
		public int SessionEpoch { get; }
		public string PlayerId { get; }

		public FollowStatus Status { get; private set; }

		/// <summary>Highest observation level reached so far (history survives Indeterminate, A4-1).</summary>
		public FollowStatus HighestObservation { get; private set; } = FollowStatus.FollowTargetSet;

		/// <summary>
		/// Effective observation window, normalized ONCE at construction (<=0 → 10 s).
		/// The shell uses this exact value for forced-scan policy — never the raw config (A4-2).
		/// </summary>
		public float WindowS => _windowS;

		public string LastDetail { get; private set; } = "";

		public FollowVerifier(
			string commandId,
			string companionId,
			long worldUid,
			int sessionEpoch,
			string playerId,
			int pinnedNpcInstanceId,
			string pinnedNpcZdoId,
			int pinnedPlayerInstanceId,
			float distAtCall,
			float windowS,
			float movementMinM,
			float closeGainM)
		{
			CommandId = commandId ?? "cmd";
			CompanionId = companionId ?? "";
			WorldUid = worldUid;
			SessionEpoch = sessionEpoch;
			PlayerId = playerId ?? "";
			PinnedNpcInstanceId = pinnedNpcInstanceId;
			PinnedNpcZdoId = pinnedNpcZdoId ?? "";
			PinnedPlayerInstanceId = pinnedPlayerInstanceId;
			_distAtCall = distAtCall > 0f ? distAtCall : 0f;
			_windowS = windowS > 0f ? windowS : 10f;
			_movementMinM = movementMinM > 0f ? movementMinM : 1f;
			_requiredClosing = Math.Max(0.25f, Math.Min(closeGainM > 0f ? closeGainM : 2f, _distAtCall * 0.4f));
			Status = FollowStatus.FollowTargetSet;
		}

		public FollowStatus Abort(string reason, out string detail)
		{
			if (IsTerminal(Status))
			{
				detail = "already finalized as " + Status + "; abort ignored (" + reason + ")";
				return Status;
			}

			Status = FollowStatus.Aborted;
			detail = "ABORTED: observation cancelled (" + reason + "); the in-game action is NOT undone. "
				+ "Last observation: " + LastDetail;
			LastDetail = detail;
			return Status;
		}

		/// <summary>Raw approach evidence (NPC's own movement toward the player, player's approach subtracted).</summary>
		public bool Approaching(VerifyGuard g)
		{
			float closingByNpc = (_distAtCall - g.DistNow) - g.PlayerDisplacement;
			return g.NpcMovementTowardPlayer >= _movementMinM && closingByNpc >= _requiredClosing;
		}

		/// <summary>
		/// One observation tick. Guard violations finalize as Aborted; timeout first; the
		/// approach level needs FRESH uniqueness (R3-2) — otherwise the verdict stays indeterminate.
		/// </summary>
		public FollowStatus SubmitGuarded(VerifyGuard g, out string detail)
		{
			if (IsTerminal(Status))
			{
				detail = "already finalized as " + Status;
				return Status;
			}

			// 1) Pinned identity / session / player guards (R2-2, R2-3).
			if (g.SessionEpoch != SessionEpoch || g.WorldUid != WorldUid || !g.InSession)
			{
				return Abort("session/world changed (epoch " + g.SessionEpoch + " vs " + SessionEpoch
					+ ", uid " + g.WorldUid + " vs " + WorldUid + ", inSession=" + g.InSession + ")", out detail);
			}

			if (g.NpcInstanceId != PinnedNpcInstanceId || !string.Equals(g.NpcZdoId ?? "", PinnedNpcZdoId, StringComparison.Ordinal))
			{
				return Abort("NPC instance replaced (instanceId " + g.NpcInstanceId + " vs " + PinnedNpcInstanceId
					+ ", zdoId '" + g.NpcZdoId + "' vs '" + PinnedNpcZdoId + "')", out detail);
			}

			if (!string.Equals(g.CompanionId ?? "", CompanionId, StringComparison.OrdinalIgnoreCase))
			{
				return Abort("companion id changed ('" + g.CompanionId + "' vs '" + CompanionId + "')", out detail);
			}

			// A freshly verified duplicate is fatal; a STALE count is never trusted (R3-2).
			if (g.UniquenessFresh && g.DuplicateCount != 1)
			{
				return Abort("ambiguity: " + g.DuplicateCount + " instances share the id (freshly verified)", out detail);
			}

			if (!g.InstanceValid)
			{
				return Abort("pinned instance became invalid", out detail);
			}

			if (!g.InstanceAlive)
			{
				return Abort("pinned companion died during observation", out detail);
			}

			if (!g.OwnerOk)
			{
				return Abort("owner changed during observation", out detail);
			}

			if (g.PlayerInstanceId != PinnedPlayerInstanceId || !string.Equals(g.PlayerId ?? "", PlayerId, StringComparison.Ordinal))
			{
				return Abort("local player changed (instanceId " + g.PlayerInstanceId + " vs " + PinnedPlayerInstanceId
					+ ", id '" + g.PlayerId + "' vs '" + PlayerId + "')", out detail);
			}

			if (!g.PlayerAlive)
			{
				return Abort("local player died or was lost", out detail);
			}

			// 2) Timeout FIRST (a late move changes nothing). Effective window is the normalized one (A4-2).
			if (g.ElapsedS > _windowS)
			{
				FollowStatus preState = Status;
				FollowStatus lastLevel = HighestObservation;
				Status = FollowStatus.NotConfirmed;
				detail = "NOT CONFIRMED: window " + _windowS.ToString("F1") + "s expired; follow execution is NOT proven "
					+ "(no independent execution signal exists in Stage A-0). Highest observation: " + lastLevel
					+ " (current state at expiry: " + preState + "); " + EvidenceSummary(g)
					+ "; local follow target held=" + g.FollowTargetHeld + "; uniqueness fresh=" + g.UniquenessFresh;
				LastDetail = detail;
				return Status;
			}

			// 3) Observation levels — never success. Status is the CURRENT tick's evidence level
			// (Indeterminate when approach evidence lacks fresh uniqueness, A4-1); the highest
			// level ever reached is kept in HighestObservation (history is never lost).
			bool movement = g.NpcDisplacement >= _movementMinM;
			float closingByNpc = (_distAtCall - g.DistNow) - g.PlayerDisplacement;
			bool approach = g.NpcMovementTowardPlayer >= _movementMinM && closingByNpc >= _requiredClosing;

			if (approach && g.UniquenessFresh && g.DuplicateCount == 1)
			{
				Status = FollowStatus.ApproachObserved;
				RaiseObservation(FollowStatus.ApproachObserved);
				detail = "APPROACH OBSERVED (observation only, NOT proven follow execution): " + EvidenceSummary(g)
					+ ", closing by NPC " + closingByNpc.ToString("F1") + " m; local target held=" + g.FollowTargetHeld
					+ "; highest observation so far: " + HighestObservation;
			}
			else if (approach)
			{
				// A4-1: stale uniqueness makes the CURRENT state Indeterminate even if
				// ApproachObserved was reached earlier.
				Status = FollowStatus.Indeterminate;
				if (movement)
				{
					RaiseObservation(FollowStatus.MovementObserved);
				}

				detail = "INDETERMINATE: approach evidence present (" + EvidenceSummary(g) + ", closing by NPC "
					+ closingByNpc.ToString("F1") + " m) but uniqueness NOT freshly verified "
					+ "(fresh=" + g.UniquenessFresh + ", duplicates=" + g.DuplicateCount
					+ ") — current verdict indeterminate; highest observation so far: " + HighestObservation;
			}
			else if (movement)
			{
				Status = FollowStatus.MovementObserved;
				RaiseObservation(FollowStatus.MovementObserved);
				detail = "MOVEMENT OBSERVED (not follow evidence): " + EvidenceSummary(g)
					+ "; highest observation so far: " + HighestObservation;
			}
			else
			{
				Status = FollowStatus.FollowTargetSet;
				detail = "FOLLOW TARGET SET (local fact only): " + EvidenceSummary(g) + "; local target held="
					+ g.FollowTargetHeld + " — awaiting movement; highest observation so far: " + HighestObservation;
			}

			LastDetail = detail;
			return Status;
		}

		private void RaiseObservation(FollowStatus level)
		{
			if (level == FollowStatus.ApproachObserved
				|| (level == FollowStatus.MovementObserved && HighestObservation == FollowStatus.FollowTargetSet))
			{
				HighestObservation = level;
			}
		}

		private string EvidenceSummary(VerifyGuard g)
		{
			return "displacement " + g.NpcDisplacement.ToString("F1") + " m (toward player "
				+ g.NpcMovementTowardPlayer.ToString("F1") + " m), player moved " + g.PlayerDisplacement.ToString("F1")
				+ " m, distance " + _distAtCall.ToString("F1") + " -> " + g.DistNow.ToString("F1") + " m at "
				+ g.ElapsedS.ToString("F1") + " s";
		}

		public static bool IsTerminal(FollowStatus s)
		{
			return s == FollowStatus.NotConfirmed || s == FollowStatus.Aborted;
		}
	}
}
