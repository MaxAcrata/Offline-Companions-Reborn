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
		go.Add<Character>();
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

		// 12. OrderCombatStance: fresh NPC (reads Balanaced=0) -> melee via the standard setter.
		{
			var f = Build(0);
			string r = CompanionOrders.OrderCombatStance(f.Npc, CompanionSetup.StanceMelee);
			Check("stance/to-melee: APPLIED", r == "APPLIED");
			Check("stance/to-melee: zdo=3", f.Zdo.GetInt(CompanionSetup.CombatStanceHash) == CompanionSetup.StanceMelee);
			Check("stance/to-melee: standard setter reached once", f.Npc.StanceWrites == 1);
			Check("stance/to-melee: no job side effects",
				MHR_JobRules.Log.Count == 0 && AnyNotify(f, 0) && f.Npc.AppliedModes.Count == 0);
		}

		// 13. OrderCombatStance: melee -> ranged and ranged -> balanced are plain SETs.
		{
			var f = Build(0);
			f.Zdo.Set(CompanionSetup.CombatStanceHash, CompanionSetup.StanceMelee);
			Check("stance/to-ranged: APPLIED",
				CompanionOrders.OrderCombatStance(f.Npc, CompanionSetup.StanceRanged) == "APPLIED");
			Check("stance/to-ranged: zdo=2", f.Zdo.GetInt(CompanionSetup.CombatStanceHash) == CompanionSetup.StanceRanged);
			Check("stance/to-balanced: APPLIED",
				CompanionOrders.OrderCombatStance(f.Npc, CompanionSetup.StanceBalanced) == "APPLIED");
			Check("stance/to-balanced: zdo=0", f.Zdo.GetInt(CompanionSetup.CombatStanceHash) == CompanionSetup.StanceBalanced);
		}

		// 14. Repeat of the active stance: ALREADY_ACTIVE, state not flipped, no write.
		{
			var f = Build(0);
			f.Zdo.Set(CompanionSetup.CombatStanceHash, CompanionSetup.StanceMelee);
			string r = CompanionOrders.OrderCombatStance(f.Npc, CompanionSetup.StanceMelee);
			Check("stance/repeat: ALREADY_ACTIVE", r == "ALREADY_ACTIVE");
			Check("stance/repeat: zdo unchanged", f.Zdo.GetInt(CompanionSetup.CombatStanceHash) == CompanionSetup.StanceMelee);
			Check("stance/repeat: setter not called", f.Npc.StanceWrites == 0);
		}

		// 15. Guards: null / no ZDO / owner family / dead / invalid stance — with detail codes.
		{
			MHR_JobRules.Log.Clear();
			Check("stance/guard null: REJECTED",
				CompanionOrders.OrderCombatStance(null, CompanionSetup.StanceMelee, out string detail) == "REJECTED"
				&& detail == "null_npc");
			var bare = new GameObject().Add<CompanionSetup>();
			Check("stance/guard no-ZDO: REJECTED",
				CompanionOrders.OrderCombatStance(bare, CompanionSetup.StanceMelee, out detail) == "REJECTED"
				&& detail == "no_zdo");

			var f = Build(0);
			Check("stance/guard invalid stance: REJECTED",
				CompanionOrders.OrderCombatStance(f.Npc, 4, out detail) == "REJECTED" && detail == "invalid_stance"
				&& CompanionOrders.OrderCombatStance(f.Npc, -1, out detail) == "REJECTED" && detail == "invalid_stance"
				&& f.Npc.StanceWrites == 0
				&& f.Zdo.GetInt(CompanionSetup.CombatStanceHash) == CompanionSetup.StanceBalanced);

			MHR_Owner.IsMineResult = false;
			Check("stance/guard not-owner (HC_Owner): REJECTED",
				CompanionOrders.OrderCombatStance(f.Npc, CompanionSetup.StanceMelee, out detail) == "REJECTED"
				&& detail == "not_owner" && f.Npc.StanceWrites == 0);
			MHR_Owner.IsMineResult = true;
			f.Npc.GetComponent<ZNetView>().Owner = false;
			Check("stance/guard not-owner (network): REJECTED",
				CompanionOrders.OrderCombatStance(f.Npc, CompanionSetup.StanceMelee, out detail) == "REJECTED"
				&& detail == "not_owner" && f.Npc.StanceWrites == 0);
			f.Npc.GetComponent<ZNetView>().Owner = true;
			f.Npc.GetComponent<Character>().Dead = true;
			Check("stance/guard dead: REJECTED",
				CompanionOrders.OrderCombatStance(f.Npc, CompanionSetup.StanceMelee, out detail) == "REJECTED"
				&& detail == "dead" && f.Npc.StanceWrites == 0);
			f.Npc.GetComponent<Character>().Dead = false;
			Check("stance/guards: no write happened", f.Npc.StanceWrites == 0);
		}

		// 15b. Wheel parity (fix for stance_rejected while the radial menu worked):
		// the Command toggle gates the broadcast branch and direct-command replies,
		// NOT the standard directed stance handlers — so it must not reject here.
		{
			var f = Build(0);
			f.Npc.Commandable = false;
			string r = CompanionOrders.OrderCombatStance(f.Npc, CompanionSetup.StanceMelee, out string detail);
			Check("stance/command-off still APPLIED (wheel parity)", r == "APPLIED" && detail == "");
			Check("stance/command-off wrote the stance",
				f.Zdo.GetInt(CompanionSetup.CombatStanceHash) == CompanionSetup.StanceMelee);
		}

		// 16. Read-back mismatch -> UNCONFIRMED (defensive branch).
		{
			var f = Build(0);
			f.Npc.BreakStanceWrite = true;
			string r = CompanionOrders.OrderCombatStance(f.Npc, CompanionSetup.StanceMelee);
			Check("stance/unconfirmed: UNCONFIRMED", r == "UNCONFIRMED");
			Check("stance/unconfirmed: zdo unchanged", f.Zdo.GetInt(CompanionSetup.CombatStanceHash) == CompanionSetup.StanceBalanced);
			Check("stance/unconfirmed: setter attempted", f.Npc.StanceWrites == 1);
		}

		// 17. Addressed only: the other NPC's stance is untouched.
		{
			var f = Build(0);
			var other = Build(0);
			other.Zdo.Set(CompanionSetup.CombatStanceHash, CompanionSetup.StanceRanged);
			CompanionOrders.OrderCombatStance(f.Npc, CompanionSetup.StanceMelee);
			Check("stance/addressed: target melee", f.Zdo.GetInt(CompanionSetup.CombatStanceHash) == CompanionSetup.StanceMelee);
			Check("stance/addressed: other still ranged", other.Zdo.GetInt(CompanionSetup.CombatStanceHash) == CompanionSetup.StanceRanged);
			Check("stance/addressed: other not written", other.Npc.StanceWrites == 0);
		}

		// 18. OrderWorkModeToggle from idle: enable the named mode, facts via outs.
		{
			var f = Build(0);
			bool ok = CompanionOrders.OrderWorkModeToggle(f.Npc, 5, out int before, out int after);
			Check("toggle/forage on: true", ok);
			Check("toggle/forage on: before=0 after=5", before == 0 && after == 5);
			Check("toggle/forage on: zdo=5", f.Zdo.GetInt(CompanionSetup.ActionModeHash) == 5);
			Check("toggle/forage on: full mode body ran (notifies)", AnyNotify(f, 1));
		}

		// 19. OrderWorkModeToggle repeat of the ACTIVE mode: cancels to 0 (menu parity).
		{
			var f = Build(5);
			bool ok = CompanionOrders.OrderWorkModeToggle(f.Npc, 5, out int before, out int after);
			Check("toggle/forage repeat: true", ok);
			Check("toggle/forage repeat: before=5 after=0 (cancelled)", before == 5 && after == 0);
			Check("toggle/forage repeat: zdo=0", f.Zdo.GetInt(CompanionSetup.ActionModeHash) == 0);
			Check("toggle/forage repeat: full mode body ran (notifies)", AnyNotify(f, 1));
		}

		// 20. OrderWorkModeToggle over another active mode (manual menu choice respected).
		{
			var f = Build(3);
			bool ok = CompanionOrders.OrderWorkModeToggle(f.Npc, 5, out int before, out int after);
			Check("toggle/ore->forage: true", ok);
			Check("toggle/ore->forage: before=3 after=5", before == 3 && after == 5);
			Check("toggle/ore->forage: zdo=5", f.Zdo.GetInt(CompanionSetup.ActionModeHash) == 5);
			Check("toggle/ore->forage: full mode body ran (notifies)", AnyNotify(f, 1));
		}

		// 21. OrderWorkModeToggle: all seven menu modes enable then cancel.
		foreach (int m in new[] { 3, 5, 6, 7, 8, 9, 17 })
		{
			var on = Build(0);
			bool ok = CompanionOrders.OrderWorkModeToggle(on.Npc, m, out int b, out int a);
			Check("toggle/mode-" + m + ": enable b=0 a=" + m,
				ok && b == 0 && a == m && on.Zdo.GetInt(CompanionSetup.ActionModeHash) == m);
			var off = Build(m);
			ok = CompanionOrders.OrderWorkModeToggle(off.Npc, m, out b, out a);
			Check("toggle/mode-" + m + ": cancel b=" + m + " a=0",
				ok && b == m && a == 0 && off.Zdo.GetInt(CompanionSetup.ActionModeHash) == 0);
		}

		// 22. OrderWorkModeToggle guards: null / missing ZDO — false, nothing applied.
		{
			bool ok = CompanionOrders.OrderWorkModeToggle(null, 5, out int b, out int a);
			Check("toggle/guard null: false, outs -1", !ok && b == -1 && a == -1);
			var bare = new GameObject().Add<CompanionSetup>();
			ok = CompanionOrders.OrderWorkModeToggle(bare, 5, out b, out a);
			Check("toggle/guard no-zdo: false, outs -1", !ok && b == -1 && a == -1);
		}

		// 23. OrderFollowToggle from OFF: follow on, outs report the flip (S2.8).
		{
			var f = Build(0, follow: false);
			bool ok = CompanionOrders.OrderFollowToggle(f.Npc, out bool before, out bool after);
			Check("follow-toggle/on: true", ok);
			Check("follow-toggle/on: before=false after=true", !before && after);
			Check("follow-toggle/on: follow on", f.Npc.Follow);
			Check("follow-toggle/on: FollowSetByPlayer called", MHR_JobRules.Log.Contains("FollowSetByPlayer"));
			Check("follow-toggle/on: ApplyFollowMode(0) once",
				f.Npc.AppliedModes.Count == 1 && f.Npc.AppliedModes[0] == 0 && f.Npc.FollowTarget == f.Npc.Owner);
			Check("follow-toggle/on: no mode body (no notifies)", AnyNotify(f, 0));
		}

		// 24. OrderFollowToggle repeat (ON): follow off, outs report the flip.
		{
			var f = Build(0, follow: true);
			bool ok = CompanionOrders.OrderFollowToggle(f.Npc, out bool before, out bool after);
			Check("follow-toggle/off: true", ok);
			Check("follow-toggle/off: before=true after=false", before && !after);
			Check("follow-toggle/off: follow off", !f.Npc.Follow);
			Check("follow-toggle/off: ApplyFollowMode(0) once (target cleared)",
				f.Npc.AppliedModes.Count == 1 && f.Npc.AppliedModes[0] == 0 && f.Npc.FollowTarget == null);
			Check("follow-toggle/off: no mode body (no notifies)", AnyNotify(f, 0));
		}

		// 25. OrderFollowToggle ON while a non-keeps-follow job is active: job switched off.
		{
			var f = Build(15, follow: false);
			bool ok = CompanionOrders.OrderFollowToggle(f.Npc, out bool before, out bool after);
			Check("follow-toggle/repair: true", ok);
			Check("follow-toggle/repair: before=false after=true", !before && after);
			Check("follow-toggle/repair: mode reset to 0", f.Zdo.GetInt(CompanionSetup.ActionModeHash) == 0);
			Check("follow-toggle/repair: full mode body ran (notifies)", AnyNotify(f, 1));
			Check("follow-toggle/repair: OnJobSet(0) called", MHR_JobRules.Log.Contains("OnJobSet:0"));
			Check("follow-toggle/repair: ApplyFollowMode(0) once",
				f.Npc.AppliedModes.Count == 1 && f.Npc.AppliedModes[0] == 0);
			Check("follow-toggle/repair: follow on with owner target",
				f.Npc.Follow && f.Npc.FollowTarget == f.Npc.Owner);
		}

		// 26. OrderFollowToggle guards: null / missing ZDO — false, nothing applied.
		{
			bool ok = CompanionOrders.OrderFollowToggle(null, out bool b, out bool a);
			Check("follow-toggle/guard null: false, outs false", !ok && !b && !a);
			var bare = new GameObject().Add<CompanionSetup>();
			ok = CompanionOrders.OrderFollowToggle(bare, out b, out a);
			Check("follow-toggle/guard no-zdo: false, outs false", !ok && !b && !a);
		}

		// 27. TryReadFollow (S28-1): real read-back, real default, no fabricated success.
		{
			var on = Build(0, follow: true);
			bool ok = CompanionOrders.TryReadFollow(on.Npc, out bool following);
			Check("read-follow/on: true + follow on", ok && following);
			var off = Build(0, follow: false);
			ok = CompanionOrders.TryReadFollow(off.Npc, out following);
			Check("read-follow/off: true + follow off", ok && !following);
			// A loaded ZDO that never wrote FollowHash keeps the real default (true).
			var freshGo = new GameObject();
			var freshNpc = freshGo.Add<CompanionSetup>();
			freshGo.Add<ZNetView>();
			ok = CompanionOrders.TryReadFollow(freshNpc, out following);
			Check("read-follow/missing-field: true + default true", ok && following);
			// Unavailable instances never fabricate a successful read.
			ok = CompanionOrders.TryReadFollow(null, out following);
			Check("read-follow/guard null: false", !ok && !following);
			var bare = new GameObject().Add<CompanionSetup>();
			ok = CompanionOrders.TryReadFollow(bare, out following);
			Check("read-follow/guard no-zdo: false", !ok && !following);
		}

		Console.WriteLine("---");
		Console.WriteLine($"passed: {_passed}, failed: {_failed}");
		return _failed == 0 ? 0 : 1;
	}
}
