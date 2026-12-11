using System;
using System.Collections.Generic;

// Minimal Unity + OCRS fakes so the REAL CompanionOrders.cs can be source-linked and
// exercised without the game. Same approach as tests/Companions.MinimalRecall.Tests.
// MHR_JobRules carries the real documented semantics (HasJob/KeepsFollow/OnJobSet)
// because CompanionOrders branches on them; the rest is instrumentation only.

namespace UnityEngine
{
	public class Object
	{
		private static int _next;
		private readonly int _id = ++_next;
		public int GetInstanceID() => _id;
	}

	public class Component : Object
	{
		public GameObject gameObject;
		public T GetComponent<T>() => gameObject.Get<T>();
	}

	public class GameObject : Object
	{
		private readonly List<Component> _parts = new List<Component>();
		public T Add<T>() where T : Component, new()
		{
			var p = new T { gameObject = this };
			_parts.Add(p);
			return p;
		}

		public T Get<T>()
		{
			foreach (var p in _parts)
			{
				if (p is T t) return t;
			}

			return default;
		}
	}
}

public class ZDO
{
	private readonly Dictionary<int, object> _fields = new Dictionary<int, object>();
	public int GetInt(int key) => _fields.TryGetValue(key, out var v) ? (int)v : 0;
	public void Set(int key, int v) => _fields[key] = v;
	public void Set(int key, bool v) => _fields[key] = v;
	public bool GetBool(int key, bool defaultValue = false) =>
		_fields.TryGetValue(key, out var v) ? (bool)v : defaultValue;
}

// Valheim Character, only what CompanionOrders.OrderCombatStance checks.
public class Character : UnityEngine.Component
{
	public bool Dead;
	public bool IsDead() => Dead;
}

public class ZNetView : UnityEngine.Component
{
	public readonly ZDO Data = new ZDO();
	public bool Owner = true; // network ownership gate, mirrors Valheim ZNetView.IsOwner()
	public ZDO GetZDO() => Data;
	public bool IsOwner() => Owner;
}

namespace Companions
{
	public class CompanionSetup : UnityEngine.Component
	{
		public static readonly int ActionModeHash = 1;
		public static readonly int FollowHash = 2;
		public static readonly int CombatStanceHash = 4;

		// Same values as the real CompanionSetup.cs:114-120.
		public const int StanceBalanced = 0;
		public const int StancePassive = 1;
		public const int StanceRanged = 2;
		public const int StanceMelee = 3;

		public bool Follow = true;
		public void SetFollow(bool v) => Follow = v;
		public bool GetFollow() => Follow;

		public readonly List<int> AppliedModes = new List<int>();
		public UnityEngine.GameObject FollowTarget;
		public UnityEngine.GameObject Owner;

		// Stance instrumentation: mirrors the real ZDO-backed accessors minus
		// MHR_Recover.Cancel (not source-linked); StanceWrites proves whether the
		// standard setter was reached, BreakStanceWrite simulates a failed write.
		public bool Commandable = true;
		public int StanceWrites;
		public bool BreakStanceWrite;

		public bool GetIsCommandable() => Commandable;

		public int GetCombatStance() =>
			GetComponent<ZNetView>()?.GetZDO()?.GetInt(CombatStanceHash) ?? 0;

		public void SetCombatStance(int stance)
		{
			StanceWrites++;
			if (BreakStanceWrite)
			{
				return;
			}
			GetComponent<ZNetView>()?.GetZDO()?.Set(CombatStanceHash, stance);
		}

		public void ApplyFollowMode(int mode, bool force = false)
		{
			AppliedModes.Add(mode);
			FollowTarget = Follow && Owner != null ? Owner : null;
		}
	}

	// Ownership gate used by OrderCombatStance; toggleable for tests.
	public static class MHR_Owner
	{
		public static bool IsMineResult = true;
		public static bool IsMine(UnityEngine.Component c) => IsMineResult;
	}

	public class CompanionAI : UnityEngine.Component
	{
		public UnityEngine.GameObject Target;
		public void SetFollowTarget(UnityEngine.GameObject go) => Target = go;
	}

	public class HarvestController : UnityEngine.Component
	{
		public int Notifies;
		public bool IsActive;
		public void NotifyActionModeChanged() => Notifies++;
	}

	public class SmeltController : UnityEngine.Component
	{
		public int Notifies;
		public void NotifyActionModeChanged() => Notifies++;
	}

	public class FarmController : UnityEngine.Component
	{
		public int Notifies;
		public void NotifyActionModeChanged() => Notifies++;
	}

	public class FishController : UnityEngine.Component
	{
		public int Notifies;
		public void NotifyActionModeChanged() => Notifies++;
	}

	public class CookController : UnityEngine.Component
	{
		public int Notifies;
		public void NotifyActionModeChanged() => Notifies++;
	}

	public class HuntController : UnityEngine.Component
	{
		public int Notifies;
		public void NotifyActionModeChanged() => Notifies++;
	}

	public class UpkeepController : UnityEngine.Component
	{
		public int Notifies;
		public void NotifyActionModeChanged() => Notifies++;
	}

	// Real documented semantics from MHR_ToolKeeper.cs:916-998:
	// HasJob = mode != 0; KeepsFollow = Hunt/Wood/Stone/Ore/Forage;
	// OnJobSet turns Follow off for non-keeps-follow jobs and restores it at mode 0.
	public static class MHR_JobRules
	{
		private static readonly int FollowPausedHash = 3;
		public static readonly List<string> Log = new List<string>();

		public static bool HasJob(CompanionSetup cs)
		{
			ZDO zdo = cs.GetComponent<ZNetView>().GetZDO();
			return zdo.GetInt(CompanionSetup.ActionModeHash) != 0;
		}

		public static bool KeepsFollow(int mode) =>
			mode == 7 || mode == 1 || mode == 2 || mode == 3 || mode == 5;

		public static void FollowSetByPlayer(CompanionSetup cs)
		{
			Log.Add("FollowSetByPlayer");
			ZDO zdo = cs.GetComponent<ZNetView>().GetZDO();
			if (zdo.GetBool(FollowPausedHash))
			{
				zdo.Set(FollowPausedHash, false);
			}
		}

		public static void OnJobSet(CompanionSetup cs, int mode)
		{
			Log.Add("OnJobSet:" + mode);
			ZDO zdo = cs.GetComponent<ZNetView>().GetZDO();
			if (mode != 0)
			{
				if (!KeepsFollow(mode) && cs.GetFollow())
				{
					cs.SetFollow(false);
					zdo.Set(FollowPausedHash, true);
				}
			}
			else if (zdo.GetBool(FollowPausedHash))
			{
				zdo.Set(FollowPausedHash, false);
				cs.SetFollow(true);
			}
		}
	}
}
