using UnityEngine;

namespace Companions;

/// <summary>
/// Public addressed-order facade for MartinBridge. Runs the exact sequences the radial
/// menu runs for Follow / Wood / Stone / Repair and Restock (CompanionRadialMenu.ToggleFollow
/// and CompanionRadialMenu.SetActionMode), so no NPC mechanic is reimplemented here.
///
/// Caller must pass the exact loaded CompanionSetup instance and call from the Unity main
/// thread during a normal Update after OCRS/NPC are loaded. This is a synchronous call:
/// no queue, no epoch, no background work — session/ownership guards live in MartinBridge.
/// A call being made is never proof the NPC executed the order.
///
/// OrderFollow turns Follow ON (not a toggle) and preserves the menu's rule:
/// an active job that does not KeepsFollow is switched off first. OrderWorkMode is
/// SET-semantics (not the menu's toggle): repeating the same mode is a no-op.
/// OrderWorkModeToggle keeps the menu's toggle: repeating the active mode cancels to 0.
/// OrderFollowToggle keeps the menu's ToggleFollow: repeating «follow me» stops following.
/// </summary>
public static class CompanionOrders
{
	/// <summary>
	/// Radial-menu ToggleFollow() body with Follow forced ON (CompanionRadialMenu.cs:1733):
	/// SetFollow(true) → MHR_JobRules.FollowSetByPlayer → if an active job does not keep
	/// follow, switch the job off via the SetActionMode(0) body; otherwise ApplyFollowMode
	/// with the current mode. Only this NPC is touched.
	/// </summary>
	public static void OrderFollow(CompanionSetup npc)
	{
		if (npc == null)
		{
			return;
		}

		ZNetView nview = npc.GetComponent<ZNetView>();
		ZDO zdo = nview != null ? nview.GetZDO() : null;
		if (zdo == null)
		{
			return;
		}

		npc.SetFollow(true);
		MHR_JobRules.FollowSetByPlayer(npc);

		int mode = zdo.GetInt(CompanionSetup.ActionModeHash);
		if (MHR_JobRules.HasJob(npc) && !MHR_JobRules.KeepsFollow(mode))
		{
			// Same branch as ToggleFollow: a non-keeps-follow job (e.g. Repair and Restock)
			// is switched off by the full SetActionMode(0) body before follow is applied.
			ApplyModeBody(npc, 0);
			return;
		}

		npc.ApplyFollowMode(mode);
	}

	/// <summary>
	/// Radial-menu ToggleFollow() body (CompanionRadialMenu.cs:1733) for the voice follow
	/// toggle: inverts the NPC's current follow flag through SetFollow, runs FollowSetByPlayer
	/// and — when turning follow ON — switches a non-keeps-follow job off via the standard
	/// ApplyModeBody(0) exactly like the wheel. Reports the actual follow state before/after
	/// so the transport can tell activation from cancellation (follow_on/follow_off read-back).
	/// Returns false when the instance is unusable (null / no loaded ZDO): nothing is changed
	/// and both outs stay false. Stance and auto-pickup are never touched.
	/// </summary>
	public static bool OrderFollowToggle(CompanionSetup npc, out bool followingBefore, out bool followingAfter)
	{
		followingBefore = false;
		followingAfter = false;
		if (npc == null)
		{
			return false;
		}

		ZNetView nview = npc.GetComponent<ZNetView>();
		ZDO zdo = nview != null ? nview.GetZDO() : null;
		if (zdo == null)
		{
			return false;
		}

		bool flag = !npc.GetFollow();
		followingBefore = !flag;
		followingAfter = flag;

		npc.SetFollow(flag);
		MHR_JobRules.FollowSetByPlayer(npc);

		int mode = zdo.GetInt(CompanionSetup.ActionModeHash);
		if (flag && MHR_JobRules.HasJob(npc) && !MHR_JobRules.KeepsFollow(mode))
		{
			// Same branch as ToggleFollow: picking Follow turns a non-keeps-follow job
			// off through the full SetActionMode(0) body before follow is applied.
			ApplyModeBody(npc, 0);
			return true;
		}

		npc.ApplyFollowMode(mode);
		return true;
	}

	/// <summary>
	/// Main-thread read-back of the NPC's follow flag for the MartinBridge assembly
	/// (S28-1): CompanionSetup.GetFollow()/FollowHash are internal to Companions, so the
	/// plugin must not call them directly. Null NPC or no loaded ZDO → false (never a
	/// fabricated successful read); a loaded ZDO missing the FollowHash field keeps the
	/// real GetFollow default (true). Same semantics as CompanionSetup.GetFollow for
	/// every case where this returns true.
	/// </summary>
	public static bool TryReadFollow(CompanionSetup npc, out bool following)
	{
		following = false;
		if (npc == null)
		{
			return false;
		}

		ZNetView nview = npc.GetComponent<ZNetView>();
		ZDO zdo = nview != null ? nview.GetZDO() : null;
		if (zdo == null)
		{
			return false;
		}

		following = zdo.GetBool(CompanionSetup.FollowHash, defaultValue: true);
		return true;
	}

	/// <summary>
	/// SetActionMode body (CompanionRadialMenu.cs:1752) with SET semantics: when the NPC is
	/// already in <paramref name="mode"/> this is a no-op, so repeating a voice order never
	/// stops the work. The radial menu keeps its own toggle behaviour.
	/// </summary>
	public static void OrderWorkMode(CompanionSetup npc, int mode)
	{
		if (npc == null)
		{
			return;
		}

		ZNetView nview = npc.GetComponent<ZNetView>();
		ZDO zdo = nview != null ? nview.GetZDO() : null;
		if (zdo == null)
		{
			return;
		}

		if (zdo.GetInt(CompanionSetup.ActionModeHash) == mode)
		{
			return;
		}

		ApplyModeBody(npc, mode);
	}

	/// <summary>
	/// SetActionMode toggle body (CompanionRadialMenu.cs:1744) for the voice toggle
	/// commands: when the NPC is already in <paramref name="mode"/> the standard menu
	/// procedure cancels the work mode to ActionMode=0; otherwise the mode is enabled.
	/// Same main-thread contract as OrderWorkMode; only the standard ApplyModeBody
	/// sequence runs, so no work-mode mechanic is reimplemented here. This is a work-mode
	/// cancel only — Follow, stance and auto-pickup are never touched.
	/// Reports the actual <paramref name="modeBefore"/> and <paramref name="modeAfter"/>
	/// so the transport can tell activation from cancellation. Returns false when the
	/// instance is unusable (null / no loaded ZDO): nothing is changed and both outs
	/// stay -1. Manual menu choices are respected because the toggle is decided from the
	/// NPC's current HC_ActionMode immediately before applying.
	/// </summary>
	public static bool OrderWorkModeToggle(CompanionSetup npc, int mode, out int modeBefore, out int modeAfter)
	{
		modeBefore = -1;
		modeAfter = -1;
		if (npc == null)
		{
			return false;
		}

		ZNetView nview = npc.GetComponent<ZNetView>();
		ZDO zdo = nview != null ? nview.GetZDO() : null;
		if (zdo == null)
		{
			return false;
		}

		int current = zdo.GetInt(CompanionSetup.ActionModeHash);
		int target = current != mode ? mode : 0;
		ApplyModeBody(npc, target);
		modeBefore = current;
		modeAfter = target;
		return true;
	}

	/// <summary>
	/// Voice combat-mode order with SET semantics: switches exactly this NPC's
	/// HC_CombatStance through the standard SetCombatStance path the radial menu and the
	/// stance keys use (MHR_Recover cancel + ZDO write) — no combat logic is duplicated here.
	/// Guards mirror the standard directed stance handlers: the radial menu applies a
	/// stance under network ownership only (CompanionRadialMenu Update/ExecuteSelectedAction,
	/// EnsureOwnership + IsOwner) and MHR_StanceKeys checks IsMine for the aimed switch;
	/// the Command toggle (HC_IsCommandable) gates the broadcast branch and direct-command
	/// replies, NOT the standard stance handlers — so it is not a stance guard here.
	/// Self-guarded (loaded ZDO, owner, alive) because no transport dispatches stance
	/// commands yet; the caller must pass a uniquely resolved instance (sticky
	/// HC_CompanionId) from the Unity main thread during a normal Update after OCRS is loaded.
	/// Repeating the active stance is a no-op. Returns APPLIED when the read-back confirms
	/// the write, ALREADY_ACTIVE when the stance is already set, REJECTED when any guard
	/// fails (see <c>detail</c>), UNCONFIRMED when the read-back does not match.
	/// </summary>
	public static string OrderCombatStance(CompanionSetup npc, int stance)
	{
		return OrderCombatStance(npc, stance, out _);
	}

	/// <param name="detail">
	/// Diagnostic code for a rejection: null_npc | invalid_stance | no_zdo | not_owner |
	/// dead. Empty for APPLIED / ALREADY_ACTIVE / UNCONFIRMED. Free of free-form text —
	/// safe to log next to the command id.
	/// </param>
	public static string OrderCombatStance(CompanionSetup npc, int stance, out string detail)
	{
		detail = "";
		if (npc == null)
		{
			detail = "null_npc";
			return "REJECTED";
		}
		if (stance != CompanionSetup.StanceBalanced && stance != CompanionSetup.StancePassive
			&& stance != CompanionSetup.StanceRanged && stance != CompanionSetup.StanceMelee)
		{
			detail = "invalid_stance";
			return "REJECTED";
		}

		ZNetView nview = npc.GetComponent<ZNetView>();
		ZDO zdo = nview != null ? nview.GetZDO() : null;
		if (zdo == null)
		{
			detail = "no_zdo";
			return "REJECTED";
		}

		if (!MHR_Owner.IsMine(npc))
		{
			detail = "not_owner";
			return "REJECTED";
		}

		// The radial menu's stance gate (EnsureOwnership already ran in the transport):
		// write only what this game owns — the network-ownership half of the owner checks.
		if (!nview.IsOwner())
		{
			detail = "not_owner";
			return "REJECTED";
		}

		Character body = npc.GetComponent<Character>();
		if (body == null || body.IsDead())
		{
			detail = "dead";
			return "REJECTED";
		}

		if (npc.GetCombatStance() == stance)
		{
			return "ALREADY_ACTIVE";
		}

		npc.SetCombatStance(stance);
		return npc.GetCombatStance() == stance ? "APPLIED" : "UNCONFIRMED";
	}

	/// <summary>
	/// Verbatim SetActionMode body (CompanionRadialMenu.cs:1752-1769), minus the toggle:
	/// ZDO mode write → MHR_JobRules.OnJobSet → Harvest notify → ApplyFollowMode → notify
	/// the remaining job controllers. Order is preserved so controllers observe the change.
	/// </summary>
	private static void ApplyModeBody(CompanionSetup npc, int mode)
	{
		ZNetView nview = npc.GetComponent<ZNetView>();
		ZDO zdo = nview != null ? nview.GetZDO() : null;
		if (zdo == null)
		{
			return;
		}

		zdo.Set(CompanionSetup.ActionModeHash, mode);
		MHR_JobRules.OnJobSet(npc, mode);
		npc.GetComponent<HarvestController>()?.NotifyActionModeChanged();
		npc.ApplyFollowMode(mode);
		npc.GetComponent<SmeltController>()?.NotifyActionModeChanged();
		npc.GetComponent<FarmController>()?.NotifyActionModeChanged();
		npc.GetComponent<FishController>()?.NotifyActionModeChanged();
		npc.GetComponent<CookController>()?.NotifyActionModeChanged();
		npc.GetComponent<HuntController>()?.NotifyActionModeChanged();
		npc.GetComponent<UpkeepController>()?.NotifyActionModeChanged();
	}
}
