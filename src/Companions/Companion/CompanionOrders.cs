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
