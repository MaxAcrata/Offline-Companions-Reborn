using System;
using System.Globalization;
using BepInEx;
using BepInEx.Configuration;
using Companions;
using UnityEngine;

namespace MartinBridge
{
	/// <summary>
	/// Stage A-0 experimental bridge to OCRS. Constraints honored:
	/// - only public APIs + ZDO reads (no reflection, no ZDO writes, no HTTP, no Harmony patches);
	/// - every game-object access happens inside Update() = Unity main thread;
	/// - commands are refused unless the resolver is Bound to Martin's permanent HC_CompanionId;
	/// - a follow call is never treated as success without confirmed NPC movement.
	/// </summary>
	[BepInPlugin(PluginGuid, PluginName, PluginVersion)]
	[BepInDependency("Maddhattr.OfflineCompanionsReborn", BepInDependency.DependencyFlags.HardDependency)]
	public class MartinBridgePlugin : BaseUnityPlugin
	{
		public const string PluginGuid = "Martin.Bridge";
		public const string PluginName = "MartinBridge";
		public const string PluginVersion = "0.1.0-a0";

		private const string OcrsGuid = "Maddhattr.OfflineCompanionsReborn";

		private ConfigEntry<string> _expectedName;
		private ConfigEntry<float> _probeIntervalS;
		private ConfigEntry<KeyCode> _followTestKey;
		private ConfigEntry<float> _followWindowS;
		private ConfigEntry<float> _followDisplacementM;

		private bool _active;
		private bool _signatureBroken;
		private string _boundId = "";
		private BindState _lastState = BindState.NotLoaded;
		private string _lastDetail = "";
		private float _probeTimer;

		private FollowVerifier _follow;
		private float _followStart;
		private Vector3 _followStartPos;

		private void Awake()
		{
			_expectedName = Config.Bind("Binding", "ExpectedName", "Martin",
				"Name (ZDO HC_Name) used only for the INITIAL pick; identity is the permanent HC_CompanionId.");
			_probeIntervalS = Config.Bind("Probe", "IntervalSeconds", 5f,
				"How often to log the bound companion state (seconds, min 1).");
			_followTestKey = Config.Bind("Command", "FollowTestKey", KeyCode.F9,
				"Key that triggers the one safe command (follow the player). KeyCode.None disables it.");
			_followWindowS = Config.Bind("Command", "FollowConfirmWindowSeconds", 10f,
				"Window to observe NPC movement after the follow call before reporting NOT CONFIRMED.");
			_followDisplacementM = Config.Bind("Command", "FollowDisplacementMeters", 2f,
				"How far the companion itself must move to count the follow call as confirmed.");

			_active = true;
			Logger.LogInfo($"MartinBridge {PluginVersion} loaded. OCRS GUID={OcrsGuid} (hard dependency). "
				+ "Stage A-0: main-thread only, no HTTP/Harmony/reflection/ZDO-writes. "
				+ $"Companions assembly: {typeof(CompanionSetup).Assembly.Location}");
		}

		private void OnDestroy()
		{
			_active = false;
		}

		/// <summary>
		/// Everything game-related runs here = Unity main thread. No background threads exist in this plugin.
		/// </summary>
		private void Update()
		{
			if (!_active || _signatureBroken)
			{
				return;
			}

			try
			{
				_probeTimer -= Time.unscaledDeltaTime;
				if (_probeTimer <= 0f)
				{
					_probeTimer = Mathf.Max(1f, _probeIntervalS.Value);
					ProbeAndLog();
				}

				if (_followTestKey.Value != KeyCode.None && Input.GetKeyDown(_followTestKey.Value))
				{
					StartFollowTest();
				}

				if (_follow != null)
				{
					TickFollowTest();
				}
			}
			catch (MissingMethodException e)
			{
				_signatureBroken = true;
				_active = false;
				Logger.LogError("DISABLED — OCRS signature mismatch: " + e.Message);
			}
			catch (TypeLoadException e)
			{
				_signatureBroken = true;
				_active = false;
				Logger.LogError("DISABLED — type load failed (assembly mismatch): " + e.Message);
			}
			catch (Exception e)
			{
				Logger.LogError("Update error (bridge keeps running): " + e);
			}
		}

		private void ProbeAndLog()
		{
			System.Collections.Generic.List<Candidate> candidates = StateProbe.CollectCandidates();
			BindResult result = MartinBinder.Evaluate(candidates, _boundId, _expectedName.Value, LocalOwnerId());

			if (result.State != _lastState || result.CompanionId != _boundId || result.Detail != _lastDetail)
			{
				Logger.LogInfo($"bind-state: {result.State} — {result.Detail}");
			}

			_lastState = result.State;
			_lastDetail = result.Detail;

			// Keep the id through Dead (resurrect preserves HC_CompanionId); clear when it is gone.
			_boundId = result.State == BindState.Bound || result.State == BindState.Dead
				? result.CompanionId
				: "";

			if (result.State == BindState.Bound)
			{
				CompanionSetup setup = StateProbe.FindById(_boundId);
				if (setup == null)
				{
					Logger.LogWarning("state: bound instance disappeared between binder and lookup — commands refused");
					return;
				}

				StateSnapshot snap = StateProbe.TryCapture(setup);
				Logger.LogInfo("state: " + snap.ToLogLine());
			}
			else
			{
				Logger.LogInfo("state: unknown (not bound) — commands refused");
				foreach (Candidate c in candidates)
				{
					Logger.LogDebug("candidate: " + StateProbe.DescribeCandidate(c));
				}
			}
		}

		private void StartFollowTest()
		{
			if (_lastState != BindState.Bound || string.IsNullOrEmpty(_boundId))
			{
				Logger.LogWarning($"command follow_player REFUSED: resolver state={_lastState} ({_lastDetail})");
				return;
			}

			Player player = Player.m_localPlayer;
			if (player == null)
			{
				Logger.LogWarning("command follow_player REFUSED: no local player");
				return;
			}

			CompanionSetup setup = StateProbe.FindById(_boundId);
			if (setup == null)
			{
				Logger.LogWarning("command follow_player REFUSED: bound instance not loaded");
				return;
			}

			CompanionAI ai = setup.GetComponent<CompanionAI>();
			if (ai == null)
			{
				Logger.LogWarning("command follow_player REFUSED: CompanionAI component missing");
				return;
			}

			try
			{
				ai.SetFollowTarget(player.gameObject);

				float d0 = Vector3.Distance(player.transform.position, setup.transform.position);
				_followStartPos = setup.transform.position;
				_followStart = Time.unscaledTime;
				_follow = new FollowVerifier(d0, _followWindowS.Value, _followDisplacementM.Value);

				// Deviation note (CODEX_FEASIBILITY.md §4): the in-game Direct* path also runs
				// MHR_Owner.TakeControl / CancelExistingActions — both internal. This prototype
				// calls only the public method and verifies the outcome by movement.
				Logger.LogInfo($"command follow_player CALLED (id={_boundId}) — NOT success yet; awaiting NPC movement "
					+ $"(window {_followWindowS.Value}s, displacement >= {_followDisplacementM.Value}m)");
			}
			catch (Exception e)
			{
				_follow = null;
				Logger.LogError("command follow_player FAILED on call: " + e.GetType().Name + ": " + e.Message);
			}
		}

		private void TickFollowTest()
		{
			Player player = Player.m_localPlayer;
			CompanionSetup setup = _boundId.Length > 0 ? StateProbe.FindById(_boundId) : null;
			if (player == null || setup == null)
			{
				_follow = null;
				Logger.LogWarning("follow verification ABORTED: player or bound instance lost");
				return;
			}

			float distNow = Vector3.Distance(player.transform.position, setup.transform.position);
			float displacement = Vector3.Distance(_followStartPos, setup.transform.position);
			float elapsed = Time.unscaledTime - _followStart;

			FollowOutcome outcome = _follow.Submit(distNow, displacement, elapsed, out string detail);
			if (outcome == FollowOutcome.Confirmed)
			{
				_follow = null;
				Logger.LogInfo("command follow_player CONFIRMED by NPC movement: " + detail);
			}
			else if (outcome == FollowOutcome.NotConfirmed)
			{
				_follow = null;
				Logger.LogWarning("command follow_player NOT CONFIRMED: " + detail);
			}
		}

		private static string LocalOwnerId()
		{
			Player player = Player.m_localPlayer;
			return player != null ? player.GetPlayerID().ToString(CultureInfo.InvariantCulture) : "";
		}
	}
}
