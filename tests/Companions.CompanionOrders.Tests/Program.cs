using System;
using System.Collections.Generic;
using Companions;
using UnityEngine;

// Exercises the REAL CompanionOrders.cs (source-linked) against fakes.
// Checks: full order of operations, SET no-op, Follow-vs-work semantics.

internal static class Program
{
	private static int _passed, _failed;

	private static void Check(string name, bool ok)
	{
		if (ok)
		{
			_passed++;
			Console.WriteLine("PASS " + name);
		}
		else
		{
			_failed++;
			Console.WriteLine("FAIL " + name);
		}
	}

	private sealed class Fixture
	{
		public GameObject Go;
		public CompanionSetup Npc;
		public ZDO Zdo;
		public HarvestController Harvest;
		public SmeltController Smelt;
		public FarmController Farm;
		public FishController Fish;
		public CookController Cook;
		public HuntController Hunt;
		public UpkeepController Upkeep;
	}

	private static Fixture Build(int mode, bool follow = true)
	{
		MHR_JobRules.Log.Clear();
		var go = new GameObject();
		var npc = go.Add<CompanionSetup>();
		var nview = go.Add<ZNetView>();
		nview.Data.Set(CompanionSetup.ActionModeHash, mode);
		nview.Data.Set(CompanionSetup.FollowHash, follow);
		npc.Follow = follow;
		npc.Owner = new GameObject();
		go.Add<CompanionAI>();
		return new Fixture
		{
			Go = go,
			Npc = npc,
			Zdo = nview.Data,
			Harvest = go.Add<HarvestController>(),
			Smelt = go.Add<SmeltController>(),
			Farm = go.Add<FarmController>(),
			Fish = go.Add<FishController>(),
			Cook = go.Add<CookController>(),
			Hunt = go.Add<HuntController>(),
			Upkeep = go.Add<UpkeepController>()
		};
	}

	private static bool AnyNotify(Fixture f, int expected)
	{
		return f.Harvest.Notifies == expected && f.Smelt.Notifies == expected
			&& f.Farm.Notifies == expected && f.Fish.Notifies == expected
			&& f.Cook.Notifies == expected && f.Hunt.Notifies == expected
			&& f.Upkeep.Notifies == expected;
	}

	public static int Main()
	{
		// 1. OrderFollow with no job (mode 0): full follow sequence, mode stays 0.
		{
			var f = Build(0);
			CompanionOrders.OrderFollow(f.Npc);
			Check("follow/no-job: follow on", f.Npc.Follow);
			Check("follow/no-job: FollowSetByPlayer called", MHR_JobRules.Log.Contains("FollowSetByPlayer"));
			Check("follow/no-job: mode stays 0", f.Zdo.GetInt(CompanionSetup.ActionModeHash) == 0);
			Check("follow/no-job: ApplyFollowMode(0) with owner target",
				f.Npc.AppliedModes.Count == 1 && f.Npc.AppliedModes[0] == 0 && f.Npc.FollowTarget == f.Npc.Owner);
			Check("follow/no-job: no mode body (no notifies)", AnyNotify(f, 0));
			Check("follow/no-job: no OnJobSet", !MHR_JobRules.Log.Contains("OnJobSet:0"));
		}

		// 2. OrderFollow while Wood active (KeepsFollow): job NOT cancelled, coexistence.
		{
			var f = Build(1);
			f.Harvest.IsActive = true;
			CompanionOrders.OrderFollow(f.Npc);
			Check("follow/wood: follow on", f.Npc.Follow);
			Check("follow/wood: mode still 1 (job kept)", f.Zdo.GetInt(CompanionSetup.ActionModeHash) == 1);
			Check("follow/wood: ApplyFollowMode(1) once",
				f.Npc.AppliedModes.Count == 1 && f.Npc.AppliedModes[0] == 1);
			Check("follow/wood: no mode body (no notifies)", AnyNotify(f, 0));
			Check("follow/wood: no OnJobSet", !MHR_JobRules.Log.Contains("OnJobSet:0"));
		}

		// 3. OrderFollow while Stone active (KeepsFollow): same coexistence.
		{
			var f = Build(2);
			CompanionOrders.OrderFollow(f.Npc);
			Check("follow/stone: mode still 2", f.Zdo.GetInt(CompanionSetup.ActionModeHash) == 2);
			Check("follow/stone: ApplyFollowMode(2) once",
				f.Npc.AppliedModes.Count == 1 && f.Npc.AppliedModes[0] == 2);
			Check("follow/stone: no notifies", AnyNotify(f, 0));
		}

		// 4. OrderFollow while Repair and Restock active (NOT KeepsFollow): job switched off.
		{
			var f = Build(15);
			CompanionOrders.OrderFollow(f.Npc);
			Check("follow/repair: mode reset to 0", f.Zdo.GetInt(CompanionSetup.ActionModeHash) == 0);
			Check("follow/repair: full mode body ran (notifies)", AnyNotify(f, 1));
			Check("follow/repair: OnJobSet(0) called", MHR_JobRules.Log.Contains("OnJobSet:0"));
			Check("follow/repair: ApplyFollowMode(0) only once",
				f.Npc.AppliedModes.Count == 1 && f.Npc.AppliedModes[0] == 0);
			Check("follow/repair: follow on with owner target", f.Npc.Follow && f.Npc.FollowTarget == f.Npc.Owner);
		}

		// 5. OrderWorkMode(1) from idle: full mode body, order of operations.
		{
			var f = Build(0);
			CompanionOrders.OrderWorkMode(f.Npc, 1);
			Check("work/wood: mode set to 1", f.Zdo.GetInt(CompanionSetup.ActionModeHash) == 1);
			Check("work/wood: OnJobSet(1) called", MHR_JobRules.Log.Contains("OnJobSet:1"));
			Check("work/wood: all notifies once", AnyNotify(f, 1));
			Check("work/wood: ApplyFollowMode(1) once",
				f.Npc.AppliedModes.Count == 1 && f.Npc.AppliedModes[0] == 1);
			Check("work/wood: keeps follow (KeepsFollow)", f.Npc.Follow);
		}

		// 6. OrderWorkMode(1) while already in Wood: SET no-op — work is NOT stopped.
		{
			var f = Build(1);
			f.Harvest.IsActive = true;
			CompanionOrders.OrderWorkMode(f.Npc, 1);
			Check("work/wood repeat: mode still 1", f.Zdo.GetInt(CompanionSetup.ActionModeHash) == 1);
			Check("work/wood repeat: no notifies", AnyNotify(f, 0));
			Check("work/wood repeat: no ApplyFollowMode", f.Npc.AppliedModes.Count == 0);
			Check("work/wood repeat: no OnJobSet", MHR_JobRules.Log.Count == 0);
		}

		// 7. OrderWorkMode(2) while in Wood: switch to Stone, follow kept.
		{
			var f = Build(1);
			CompanionOrders.OrderWorkMode(f.Npc, 2);
			Check("work/wood->stone: mode 2", f.Zdo.GetInt(CompanionSetup.ActionModeHash) == 2);
			Check("work/wood->stone: notifies once", AnyNotify(f, 1));
			Check("work/wood->stone: follow kept", f.Npc.Follow);
		}

		// 8. OrderWorkMode(15) from idle: Repair turns Follow OFF (OnJobSet semantics).
		{
			var f = Build(0);
			CompanionOrders.OrderWorkMode(f.Npc, 15);
			Check("work/repair: mode 15", f.Zdo.GetInt(CompanionSetup.ActionModeHash) == 15);
			Check("work/repair: OnJobSet(15) called", MHR_JobRules.Log.Contains("OnJobSet:15"));
			Check("work/repair: follow turned OFF", !f.Npc.Follow);
			Check("work/repair: notifies once", AnyNotify(f, 1));
		}

		// 9. OrderWorkMode(15) while already repairing: SET no-op.
		{
			var f = Build(15);
			CompanionOrders.OrderWorkMode(f.Npc, 15);
			Check("work/repair repeat: no-op", f.Zdo.GetInt(CompanionSetup.ActionModeHash) == 15
				&& AnyNotify(f, 0) && f.Npc.AppliedModes.Count == 0);
		}

		// 10. Second NPC untouched: only the addressed instance changes.
		{
			var f = Build(15);
			var other = Build(2);
			CompanionOrders.OrderFollow(f.Npc);
			Check("addressed: target repaired/mode 0", f.Zdo.GetInt(CompanionSetup.ActionModeHash) == 0);
			Check("addressed: other still Wood->Stone mode 2", other.Zdo.GetInt(CompanionSetup.ActionModeHash) == 2);
			Check("addressed: other not notified", AnyNotify(other, 0));
			Check("addressed: other follow state unchanged", other.Npc.Follow);
		}

		// 11. Null / missing ZDO guards: no throw, no effect.
		{
			MHR_JobRules.Log.Clear();
			CompanionOrders.OrderFollow(null);
			CompanionOrders.OrderWorkMode(null, 1);
			var bare = new GameObject().Add<CompanionSetup>();
			CompanionOrders.OrderFollow(bare);
			CompanionOrders.OrderWorkMode(bare, 1);
			Check("guards: no throw on null/missing ZDO", true);
		}

		Console.WriteLine("---");
		Console.WriteLine($"passed: {_passed}, failed: {_failed}");
		return _failed == 0 ? 0 : 1;
	}
}
