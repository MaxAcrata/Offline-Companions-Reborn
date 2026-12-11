using System;
using System.Collections.Generic;
using System.Globalization;
using BepInEx;
using BepInEx.Configuration;
using Companions;
using MartinBridge.Http;
using UnityEngine;

namespace MartinBridge
{
	/// <summary>
	/// Stage A-0 experimental bridge to OCRS. Constraints honored:
	/// - only public APIs + ZDO reads (no reflection, no direct ZDO writes, no Harmony patches);
	///   mode writes go through the OCRS CompanionOrders facade (the radial-menu bodies);
	/// - every game-object access happens inside Update() = Unity main thread;
	/// - main decisions live in BridgeCore (pure, unit-tested); this class is the Unity shell;
	/// - GetFollowTarget() is only a local read-back of the target we set — follow execution
	///   is never declared proven (no success status exists).
	/// Rev5 fixes CODEX_STAGE_A0_ACCEPTANCE_REV4.md (A4-1, A4-2).
	/// </summary>
	[BepInPlugin(PluginGuid, PluginName, PluginVersion)]
	[BepInDependency("Maddhattr.OfflineCompanionsReborn", BepInDependency.DependencyFlags.HardDependency)]
	public partial class MartinBridgePlugin : BaseUnityPlugin
	{
		public const string PluginGuid = "Martin.Bridge";
		public const string PluginName = "MartinBridge";
		public const string PluginVersion = "0.2.0-a";

		private const string OcrsGuid = "Maddhattr.OfflineCompanionsReborn";
		private const int MaxConsecutiveErrors = 20;

		private ConfigEntry<string> _expectedName;
		private ConfigEntry<string> _boundIdCfg;
		private ConfigEntry<float> _probeIntervalS;
		private ConfigEntry<float> _cacheRefreshS;
		private ConfigEntry<KeyCode> _followTestKey;
		private ConfigEntry<KeyCode> _resetBindKey;
		private ConfigEntry<float> _followWindowS;
		private ConfigEntry<float> _followMovementMinM;
		private ConfigEntry<float> _followCloseGainM;

		private BridgeCore _core;
		private RefreshGate _cacheGate;
		private VerdictPolicy _verdictPolicy;
		private bool _active;
		private bool _signatureBroken;
		private float _probeTimer;
		private int _errCount;

		// Per-command pin (the exact objects the call was made for).
		private GameObject _pinnedTargetGo;
		private CompanionSetup _pinnedSetup;
		private Vector3 _npcStartPos;
		private Vector3 _playerStartPos;
		private float _followStart;
		private FollowStatus _lastLoggedStatus = FollowStatus.FollowTargetSet;

		// Work-mode command (gather_wood / gather_stone / repair_restock) observation.
		private bool _workModeActive;
		private int _workModeExpected = -1;
		private CompanionSetup _workModeSetup;
		private float _workModeStart;

		// Follow toggle (S2.8): read-back of the NPC's follow flag, like TickWorkMode
		// reads HC_ActionMode. The FollowVerifier keeps running for diagnostics but the
		// receipt closes on the flag — voice confirmation waits for no approach evidence.
		private bool _followToggleActive;
		private bool _followToggleExpected;
		private CompanionSetup _followToggleSetup;
		private float _followToggleStart;

		private void Awake()
		{
			try
			{
				_expectedName = Config.Bind("Binding", "ExpectedName", "Martin",
					"Name (ZDO HC_Name) used only for the INITIAL pick; identity is the permanent HC_CompanionId.");
				_boundIdCfg = Config.Bind("Binding", "BoundCompanionId", "",
					"Sticky permanent id (HC_CompanionId). Written on bind, cleared on explicit reset.");
				_probeIntervalS = Config.Bind("Probe", "IntervalSeconds", 5f,
					"How often to log the bound companion state (seconds, min 1).");
				_cacheRefreshS = Config.Bind("Probe", "CacheRefreshSeconds", 1f,
					"Minimum interval between companion cache refreshes; at most one scan per frame.");
				_followTestKey = Config.Bind("Command", "FollowTestKey", KeyCode.F9,
					"Key that triggers the one safe command (follow the player). KeyCode.None disables it.");
				_resetBindKey = Config.Bind("Command", "ResetBindKey", KeyCode.F10,
					"Explicit binding reset: clears the sticky id and re-enables name matching.");
				_followWindowS = Config.Bind("Command", "FollowConfirmWindowSeconds", 10f,
					"Observation window; timeout is checked BEFORE any evidence.");
				_followMovementMinM = Config.Bind("Command", "FollowMovementMinMeters", 1f,
					"Minimum NPC's own movement for MovementObserved / ApproachObserved.");
				_followCloseGainM = Config.Bind("Command", "FollowCloseGainMeters", 2f,
					"Closing attributable to the NPC (player's own approach subtracted) needed for approach evidence.");

				_core = new BridgeCore(PersistBoundId, OnCoreAbort);
				_core.Restore(_boundIdCfg.Value);
				_cacheGate = new RefreshGate(_cacheRefreshS.Value);
				_verdictPolicy = new VerdictPolicy();
				_active = true;
                InitializeHttp();

				Logger.LogInfo($"MartinBridge {PluginVersion} loaded. OCRS GUID={OcrsGuid} (hard dependency). "
					+ "Instance pinning, session epochs, honest observation levels (no success status). "
					+ $"Companions assembly: {typeof(CompanionSetup).Assembly.Location}"
					+ (_core.BoundId.Length > 0 ? $" | restored binding: {_core.BoundId}" : ""));
			}
			catch (Exception e)
			{
				_active = false;
				_signatureBroken = true;
				Logger.LogError("MartinBridge DISABLED — Awake failed: " + e);
			}
		}

		private void OnDestroy()
		{
            StopHttp();
			if (_core != null && _core.Active != null)
			{
				_core.AbortActive("plugin destroyed", out _); // logged via onAbort with CommandId
			}

			StateProbe.ClearCache();
			BiomeProbe.Reset();
			_active = false;
		}

		private void PersistBoundId(string id)
		{
			try
			{
				_boundIdCfg.Value = id ?? "";
				Config.Save();
				Logger.LogInfo("bound id persisted: " + (id.Length > 0 ? id : "<cleared>"));
			}
			catch (Exception e)
			{
				Logger.LogError("bound id persistence FAILED (memory state kept): " + e.Message);
			}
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
				TickWorldWatch();
                TickHttp();
				RefreshCacheIfDue(force: false);

				_probeTimer -= Time.unscaledDeltaTime;
				if (_probeTimer <= 0f)
				{
					_probeTimer = Mathf.Max(1f, _probeIntervalS.Value);
					ProbeAndLog();
				}

				if (_resetBindKey.Value != KeyCode.None && Input.GetKeyDown(_resetBindKey.Value))
				{
					ResetBinding();
				}

				if (_followTestKey.Value != KeyCode.None && Input.GetKeyDown(_followTestKey.Value))
				{
					StartFollowTest();
				}

				if (_core.Active != null)
				{
					TickFollowTest();
				}
				if (_workModeActive)
				{
					TickWorkMode();
				}
				if (_followToggleActive)
				{
					TickFollowToggle();
				}

				_errCount = 0;
			}
			catch (MissingMethodException e)
			{
				Disable("signature mismatch: " + e.Message);
			}
			catch (TypeLoadException e)
			{
				Disable("type load failed (assembly mismatch): " + e.Message);
			}
			catch (Exception e)
			{
				_errCount++;
				Logger.LogError($"Update error #{_errCount} (error counter, no delay): " + e);
				if (_core.Active != null)
				{
					_core.AbortActive("update error", out _); // logged via onAbort with CommandId
				}

				if (_errCount >= MaxConsecutiveErrors)
				{
					Disable("too many consecutive Update errors");
				}
			}
		}

		private void Disable(string reason)
		{
            StopHttp();
			if (_core != null && _core.Active != null)
			{
				_core.AbortActive("plugin disabled: " + reason, out _); // logged via onAbort
			}

			_signatureBroken = true;
			_active = false;
			Logger.LogError("MartinBridge DISABLED — " + reason);
		}

		/// <summary>
		/// The ONLY cache-refresh entry point (R2-4): every scan goes through RefreshGate,
		/// which also guarantees at most one scan per frame.
		/// </summary>
		private void RefreshCacheIfDue(bool force)
		{
			if (_cacheGate.ShouldRefresh(Time.unscaledTime, Time.frameCount, force))
			{
				StateProbe.RefreshCache();
			}
		}

		private void TickWorldWatch()
		{
			ZNet zn = ZNet.instance;
			bool netPresent = zn != null;
			long uid = 0;
			if (netPresent)
			{
				uid = zn.GetWorldUID();
			}

			SessionEvent ev = _core.UpdateSession(netPresent && uid != 0, uid);
            bool playerBoundary = false;
            if (_httpStore != null)
            {
                int playerInstance = Player.m_localPlayer != null ? Player.m_localPlayer.GetInstanceID() : 0;
                if (_httpPlayerSeen && playerInstance != _httpPlayerInstance)
                {
                    _core.AdvanceSessionEpoch("local player changed");
                    playerBoundary = true;
                }
                _httpPlayerSeen = true;
                _httpPlayerInstance = playerInstance;
            }
            if ((ev != SessionEvent.None || playerBoundary) && _httpStore != null)
            {
                if (_workModeActive)
                {
                    _workModeActive = false;
                    _activeHttpId = null;
                }
                // Never attach an old-world cache to a newly published session stamp.
                StateProbe.ClearCache();
                BiomeProbe.Reset();
                PublishHttpUnavailable();
                _publishAt = Time.unscaledTime + 0.25f;
            }
			if (ev == SessionEvent.Started)
			{
				Logger.LogInfo($"session started: epoch #{_core.SessionEpoch}, world uid {_core.WorldUid}");
			}
			else if (ev == SessionEvent.WorldChanged)
			{
				Logger.LogInfo($"WORLD CHANGED: epoch #{_core.SessionEpoch}, world uid {_core.WorldUid}. "
					+ "Permanent binding kept (no name re-bind); verify or reset (F10) explicitly.");
			}
			else if (ev == SessionEvent.Lost)
			{
				Logger.LogInfo("SESSION LOST (left the world / main menu) — old commands invalidated, "
					+ $"epoch #{_core.SessionEpoch} awaits re-entry");
			}
		}

		private void ProbeAndLog()
		{
			RefreshCacheIfDue(force: true); // through the gate — one scan even if the interval already refreshed this frame
			List<Candidate> candidates = StateProbe.CachedCandidates();
			BindState prev = _core.LastState;
			string prevDetail = _core.LastDetail;
			BindResult result = _core.Probe(candidates, _expectedName.Value, LocalOwnerId());

			if (result.State != prev || result.Detail != prevDetail)
			{
				Logger.LogInfo(_httpTransport == null ? $"bind-state: {result.State} — {result.Detail}" : $"bind-state: {result.State}");
			}

			List<CompanionSetup> inst = StateProbe.FindByIdInCache(_core.BoundId);
			if (_core.BoundId.Length > 0 && inst.Count == 1)
			{
				Logger.LogInfo("state: " + StateProbe.TryCapture(inst[0]).ToLogLine());
			}
			else if (_core.BoundId.Length > 0 && inst.Count > 1)
			{
				Logger.LogWarning("state: DUPLICATE instances for bound id — commands refused");
			}
			else if (_core.BoundId.Length > 0)
			{
				Logger.LogInfo("state: bound id not loaded right now — commands refused (id kept)");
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

		private void ResetBinding()
		{
			string old = _core.BoundId;
			_core.Reset("F10"); // aborts the active observation with a CommandId log via onAbort
			// The dropped binding must not leave a biome sample behind (biome is
			// bounded by the entity identity, this is the explicit belt-and-braces).
			BiomeProbe.Reset();
			Logger.LogInfo($"BINDING RESET (was {(old.Length > 0 ? old : "<none>")}) — name matching enabled; "
				+ "a fresh F9 may re-bind immediately by name");
		}

		private string StartFollowTest(string httpId = null)
		{
			// Fresh validation right before the call — never trust the probe snapshot (R2-1 gate kept).
			RefreshCacheIfDue(force: true);
			List<Candidate> candidates = StateProbe.CachedCandidates();
			BindResult fresh = _core.Probe(candidates, _expectedName.Value, LocalOwnerId());

			Player player = Player.m_localPlayer;
			bool playerAlive = player != null && !player.IsDead();
			if (!CommandGate.AllowCommand(fresh, playerAlive, _core.InSession, out string why))
			{
				Logger.LogWarning(httpId == null ? "command follow_player REFUSED: " + why : "HTTP command refused by game guards");
				return !_core.InSession ? "session_unavailable" : !playerAlive ? "player_unavailable" : fresh.State == BindState.Bound ? "binding_unavailable" : BindingCode(fresh.State);
			}

			List<CompanionSetup> inst = StateProbe.FindByIdInCache(_core.BoundId);
			if (inst.Count != 1)
			{
				Logger.LogWarning("command follow_player REFUSED: bound instance count=" + inst.Count);
				return "binding_unavailable";
			}

			CompanionSetup setup = inst[0];
			if (!StateProbe.ValidateForCommand(setup, LocalOwnerId(), out string problem))
			{
				Logger.LogWarning(httpId == null ? "command follow_player REFUSED: " + problem : "HTTP command refused: invalid companion");
				return "binding_unavailable";
			}

			CompanionAI ai = setup.GetComponent<CompanionAI>();
			if (ai == null)
			{
				Logger.LogWarning("command follow_player REFUSED: CompanionAI component missing");
				return "binding_unavailable";
			}

			// Same ownership step the radial menu runs (EnsureOwnership) before any follow write.
			ZNetView followNview = setup.GetComponent<ZNetView>();
			if (followNview != null && !followNview.IsOwner())
			{
				followNview.ClaimOwnership();
			}

			// Pin the exact instance + player + session (R2-2/R2-3).
			var req = new StartCommandRequest
			{
				Candidates = candidates,
				ExpectedName = _expectedName.Value,
				LocalOwner = LocalOwnerId(),
				PlayerAlive = playerAlive,
				InSession = _core.InSession,
				WorldUid = _core.WorldUid,
				PlayerInstanceId = player.GetInstanceID(),
				PlayerId = LocalOwnerId(),
				NpcInstanceId = setup.GetInstanceID(),
				NpcZdoId = StateProbe.GetZdoId(setup),
				DistAtCall = Vector3.Distance(player.transform.position, setup.transform.position),
				WindowS = _followWindowS.Value,
				MovementMinM = _followMovementMinM.Value,
				CloseGainM = _followCloseGainM.Value
			};

			CommandOutcome outcome = _core.TryStartCommand(req);
			if (!outcome.Started)
			{
				Logger.LogWarning("command follow_player REFUSED: " + outcome.Refusal);
				return "binding_unavailable";
			}

			// A follow command supersedes any live observation before the id is reassigned,
			// so TickWorkMode can never write onto the follow record and the old record is
			// always terminated.
			if (_workModeActive)
			{
				_httpStore?.Complete(_activeHttpId, "aborted", "superseded");
				_workModeActive = false;
			}
			if (_followToggleActive)
			{
				_httpStore?.Complete(_activeHttpId, "aborted", "superseded");
				_followToggleActive = false;
			}

			_activeHttpId = httpId;
                _pinnedTargetGo = player.gameObject;
			_pinnedSetup = setup;
			_npcStartPos = setup.transform.position;
			_playerStartPos = player.transform.position;
			_followStart = Time.unscaledTime;
			_lastLoggedStatus = FollowStatus.FollowTargetSet;
			_verdictPolicy.Reset();
			_followToggleSetup = setup;
			_followToggleStart = Time.unscaledTime;
			_followToggleActive = true;

			try
			{
				// S2.8: menu ToggleFollow semantics — repeating «follow me» stops following.
				// The facade decides from the NPC's current follow flag on the main thread and
				// reports the actual before/after state for the follow_on/follow_off read-back.
				if (!CompanionOrders.OrderFollowToggle(setup, out bool followingBefore, out bool followingAfter))
				{
					_followToggleActive = false;
					// The verifier started by TryStartCommand must not outlive the refused
					// receipt (review finding): abort it like the exception path does.
					_core.AbortActive("OrderFollowToggle found no loaded ZDO", out _);
					Logger.LogWarning(httpId == null ? "command follow_player REFUSED: facade found no loaded ZDO" : "HTTP command refused: facade found no loaded ZDO");
					return "binding_unavailable";
				}
				_followToggleExpected = followingAfter;
				_httpStore?.Called(httpId);
				Logger.LogInfo($"command follow_player #{outcome.CommandId} CALLED (id={_core.BoundId}, "
					+ $"npc#{req.NpcInstanceId}/{req.NpcZdoId}, follow {followingBefore} -> {followingAfter}) — fact of call only. "
					+ "The follow_on/follow_off read-back confirms the locally set flag; follow execution "
					+ "is never declared proven.");
			}
			catch (Exception e) when (e is MissingMethodException || e is TypeLoadException)
			{
				throw;
			}
			catch (Exception e)
			{
				_followToggleActive = false;
				_core.AbortActive("OrderFollowToggle threw " + e.GetType().Name, out _); // logged via onAbort
				Logger.LogError("command follow_player FAILED on call: " + e.GetType().Name + ": " + e.Message);
				return "internal_error";
			}

			TickFollowToggle();
			return null;
		}

		/// <summary>
		/// Work-mode command path: the same guards as follow, then CompanionOrders.OrderWorkMode
		/// (radial SetActionMode body, SET semantics) or — for the seven toggle_* commands —
		/// CompanionOrders.OrderWorkModeToggle (the menu's own toggle: repeating the active
		/// mode cancels to 0). Returns a refusal reason or null when the call was made
		/// (invocation=called only — never proof of work).
		/// </summary>
		private string StartWorkModeCommand(string httpId, string command)
		{
			int mode;
			bool toggle = false;
			switch (command)
			{
				case "gather_wood": mode = 1; toggle = true; break;
				case "gather_stone": mode = 2; toggle = true; break;
				case "repair_restock": mode = 15; toggle = true; break;
				case "toggle_gather_ore": mode = 3; toggle = true; break;
				case "toggle_forage": mode = 5; toggle = true; break;
				case "toggle_smelt": mode = 6; toggle = true; break;
				case "toggle_hunt": mode = 7; toggle = true; break;
				case "toggle_farm": mode = 8; toggle = true; break;
				case "toggle_fish": mode = 9; toggle = true; break;
				case "toggle_cook": mode = 17; toggle = true; break;
				default: return "invalid_command";
			}

			RefreshCacheIfDue(force: true);
			List<Candidate> candidates = StateProbe.CachedCandidates();
			BindResult fresh = _core.Probe(candidates, _expectedName.Value, LocalOwnerId());

			Player player = Player.m_localPlayer;
			bool playerAlive = player != null && !player.IsDead();
			if (!CommandGate.AllowCommand(fresh, playerAlive, _core.InSession, out string why))
			{
				Logger.LogWarning("HTTP command " + command + " refused by game guards");
				return !_core.InSession ? "session_unavailable" : !playerAlive ? "player_unavailable" : fresh.State == BindState.Bound ? "binding_unavailable" : BindingCode(fresh.State);
			}

			List<CompanionSetup> inst = StateProbe.FindByIdInCache(_core.BoundId);
			if (inst.Count != 1)
			{
				Logger.LogWarning("HTTP command " + command + " refused: bound instance count=" + inst.Count);
				return "binding_unavailable";
			}

			CompanionSetup setup = inst[0];
			if (!StateProbe.ValidateForCommand(setup, LocalOwnerId(), out string problem))
			{
				Logger.LogWarning("HTTP command " + command + " refused: " + problem);
				return "binding_unavailable";
			}

			// Same ownership step the radial menu runs (EnsureOwnership) before any mode write.
			ZNetView nview = setup.GetComponent<ZNetView>();
			if (nview != null && !nview.IsOwner())
			{
				nview.ClaimOwnership();
			}

			// Supersede only after every guard passed, so a refused command never destroys
			// an in-flight observation of another command.
			if (_workModeActive)
			{
				_httpStore?.Complete(_activeHttpId, "aborted", "superseded");
				_workModeActive = false;
			}
			if (_followToggleActive)
			{
				_httpStore?.Complete(_activeHttpId, "aborted", "superseded");
				_followToggleActive = false;
			}
			if (_core.Active != null)
			{
				_core.AbortActive("superseded by work-mode command", out _);
			}

			_activeHttpId = httpId;
			_workModeSetup = setup;
			_workModeExpected = mode;
			_workModeStart = Time.unscaledTime;
			_workModeActive = true;

			try
			{
				if (toggle)
				{
					// Menu toggle semantics (CompanionRadialMenu.SetActionMode): repeating the
					// active mode cancels to 0. The facade decides from the NPC's current
					// HC_ActionMode on the main thread immediately before applying and reports
					// the facts the receipt must carry (activation vs. cancellation).
					if (!CompanionOrders.OrderWorkModeToggle(setup, mode, out int modeBefore, out int modeAfter))
					{
						_workModeActive = false;
						Logger.LogWarning("command " + command + " refused: facade found no loaded ZDO");
						return "binding_unavailable";
					}
					_workModeExpected = modeAfter;
					_httpStore?.SetModeFacts(httpId, modeBefore, modeAfter);
				}
				else
				{
					CompanionOrders.OrderWorkMode(setup, mode);
				}
				_httpStore?.Called(httpId);
				Logger.LogInfo($"command {command} CALLED (id={_core.BoundId}, mode={mode}) — fact of call only; "
					+ "mode read-back is an observed ZDO fact, not proof of NPC work.");
			}
			catch (Exception e) when (e is MissingMethodException || e is TypeLoadException)
			{
				_workModeActive = false;
				throw;
			}
			catch (Exception e)
			{
				_workModeActive = false;
				Logger.LogError("command " + command + " FAILED on call: " + e.GetType().Name + ": " + e.Message);
				return "internal_error";
			}

			TickWorkMode();
			return null;
		}

		/// <summary>
		/// <summary>
		/// Combat-stance command path (COMBAT-VOICE-02): the same guards as work mode,
		/// then CompanionOrders.OrderCombatStance — the standard SetCombatStance path
		/// (radial menu / stance keys). The adapter's APPLIED / ALREADY_ACTIVE /
		/// REJECTED / UNCONFIRMED verdict is recorded in meaning via
		/// StanceCommands.RecordOutcome; a stance set is never proof of combat
		/// behaviour. Synchronous: no observation window is kept, so an in-flight
		/// work-mode or follow observation is left untouched (different ZDO fields).
		/// </summary>
		private string StartStanceCommand(string httpId, string command)
		{
			int stance = StanceCommands.StanceFor(command);
			if (stance < 0)
			{
				return "invalid_command";
			}

			RefreshCacheIfDue(force: true);
			List<Candidate> candidates = StateProbe.CachedCandidates();
			BindResult fresh = _core.Probe(candidates, _expectedName.Value, LocalOwnerId());

			Player player = Player.m_localPlayer;
			bool playerAlive = player != null && !player.IsDead();
			if (!CommandGate.AllowCommand(fresh, playerAlive, _core.InSession, out string why))
			{
				Logger.LogWarning("HTTP command " + command + " refused by game guards");
				return !_core.InSession ? "session_unavailable" : !playerAlive ? "player_unavailable" : fresh.State == BindState.Bound ? "binding_unavailable" : BindingCode(fresh.State);
			}

			List<CompanionSetup> inst = StateProbe.FindByIdInCache(_core.BoundId);
			if (inst.Count != 1)
			{
				Logger.LogWarning("HTTP command " + command + " refused: bound instance count=" + inst.Count);
				return "binding_unavailable";
			}

			CompanionSetup setup = inst[0];
			if (!StateProbe.ValidateForCommand(setup, LocalOwnerId(), out string problem))
			{
				Logger.LogWarning("HTTP command " + command + " refused: " + problem);
				return "binding_unavailable";
			}

			// Same ownership step the radial menu runs before any write (network management).
			ZNetView nview = setup.GetComponent<ZNetView>();
			if (nview != null && !nview.IsOwner())
			{
				nview.ClaimOwnership();
			}

			string code;
			try
			{
				code = CompanionOrders.OrderCombatStance(setup, stance, out string stanceDetail);
				Logger.LogInfo($"command {command} CALLED (id={_core.BoundId}, stance={stance}, result={code}"
					+ (stanceDetail.Length > 0 ? " detail=" + stanceDetail : "") + ") — fact of call only; "
					+ "a stance set is not proof of combat behaviour.");
			}
			catch (Exception e) when (e is MissingMethodException || e is TypeLoadException)
			{
				throw;
			}
			catch (Exception e)
			{
				Logger.LogError("command " + command + " FAILED on call: " + e.GetType().Name + ": " + e.Message);
				return "internal_error";
			}

			ZDO zdo = nview != null ? nview.GetZDO() : null;
			int actual = zdo != null ? zdo.GetInt("HC_CombatStance".GetStableHashCode(), StateProbe.ModeUnknown) : StateProbe.ModeUnknown;
			string observation = actual == StateProbe.ModeUnknown ? "stance_unknown" : "stance_" + actual.ToString(CultureInfo.InvariantCulture);
			StanceCommands.RecordOutcome(_httpStore, httpId, code, observation);
			return null;
		}

		/// Reads HC_ActionMode back from the pinned instance. Confirms the mode was set
		/// (terminal reason mode_confirmed) or times out (observation_window_expired).
		/// verdict is always not_confirmed: a set mode is not proof of NPC work.
		/// </summary>
		private void TickWorkMode()
		{
			if (!_workModeActive || _httpStore == null) return;

			CompanionSetup setup = StateProbe.FindByInstanceId(_workModeSetup != null ? _workModeSetup.GetInstanceID() : 0);
			if (setup == null || setup != _workModeSetup)
			{
				_httpStore.Complete(_activeHttpId, "aborted", "npc_instance_replaced");
				_workModeActive = false;
				_activeHttpId = null;
				return;
			}

			ZNetView nview = setup.GetComponent<ZNetView>();
			ZDO zdo = nview != null ? nview.GetZDO() : null;
			if (zdo == null)
			{
				_httpStore.Complete(_activeHttpId, "aborted", "npc_instance_replaced");
				_workModeActive = false;
				_activeHttpId = null;
				return;
			}

			int mode = zdo.GetInt("HC_ActionMode".GetStableHashCode(), StateProbe.ModeUnknown);
			string observation = mode == StateProbe.ModeUnknown ? "mode_unknown" : "mode_" + mode.ToString(CultureInfo.InvariantCulture);
			_httpStore.Observe(_activeHttpId, observation, observation, null);

			if (mode == _workModeExpected)
			{
				_httpStore.Complete(_activeHttpId, "not_confirmed", "mode_confirmed");
				_workModeActive = false;
				_activeHttpId = null;
				return;
			}

			// Work-mode read-back shares the follow observation window (FollowConfirmWindowSeconds).
			if (Time.unscaledTime - _workModeStart >= _followWindowS.Value)
			{
				_httpStore.Complete(_activeHttpId, "not_confirmed", "observation_window_expired");
				_workModeActive = false;
				_activeHttpId = null;
			}
		}

		/// <summary>
		/// Reads the pinned instance's follow flag back. Confirms the toggle target was
		/// applied (terminal reason follow_confirmed) or times out. verdict is always
		/// not_confirmed: a set follow flag is not proof of follow execution.
		/// </summary>
		private void TickFollowToggle()
		{
			if (!_followToggleActive || _httpStore == null) return;
			if (_activeHttpId == null)
			{
				// The record was already terminated elsewhere (e.g. the verifier's
				// NotConfirmed) — first-terminal-wins; stop ticking.
				_followToggleActive = false;
				return;
			}

			CompanionSetup setup = StateProbe.FindByInstanceId(_followToggleSetup != null ? _followToggleSetup.GetInstanceID() : 0);
			if (setup == null || setup != _followToggleSetup)
			{
				_httpStore.Complete(_activeHttpId, "aborted", "npc_instance_replaced");
				_followToggleActive = false;
				_activeHttpId = null;
				return;
			}

			// S28-1: CompanionSetup.GetFollow is internal to Companions — read through
			// the public facade; a failed read (unloaded/replaced) never fabricates success.
			if (!CompanionOrders.TryReadFollow(setup, out bool following))
			{
				_httpStore.Complete(_activeHttpId, "aborted", "npc_instance_replaced");
				_followToggleActive = false;
				_activeHttpId = null;
				return;
			}
			string observation = following ? "follow_on" : "follow_off";
			_httpStore.Observe(_activeHttpId, observation, observation, null);

			if (following == _followToggleExpected)
			{
				_httpStore.Complete(_activeHttpId, "not_confirmed", "follow_confirmed");
				_followToggleActive = false;
				_activeHttpId = null;
				return;
			}

			if (Time.unscaledTime - _followToggleStart >= _followWindowS.Value)
			{
				_httpStore.Complete(_activeHttpId, "not_confirmed", "observation_window_expired");
				_followToggleActive = false;
				_activeHttpId = null;
			}
		}

		private void TickFollowTest()
		{
			FollowVerifier v = _core.Active;
			Player player = Player.m_localPlayer;

			// The pinned Unity instance is the ONLY acceptable target (R2-2) — lookup by identity.
			CompanionSetup setup = StateProbe.FindByInstanceId(v.PinnedNpcInstanceId);
			if (setup == null || setup != _pinnedSetup)
			{
				_core.AbortActive("pinned NPC instance no longer loaded (unload or replacement)", out _);
				return;
			}

			VerifyGuard guard = BuildGuard(v, setup, player);

			// A4-2: verdict policy uses the verifier's EFFECTIVE window (normalized once at
			// command start), never the raw config value. A4-1: while the current state is not
			// ApproachObserved and approach evidence exists (incl. Indeterminate), one freshness
			// re-check per indeterminacy episode goes through the gate (never per-frame scans).
			bool verdictTick = _verdictPolicy.ShouldForceScan(
				_core.Active.Status, _core.Active.Approaching(guard), guard.ElapsedS, v.WindowS);
			if (verdictTick && !guard.UniquenessFresh)
			{
				RefreshCacheIfDue(force: true);
				CompanionSetup again = StateProbe.FindByInstanceId(v.PinnedNpcInstanceId);
				if (again == null || again != _pinnedSetup)
				{
					_core.AbortActive("pinned NPC instance lost during freshness re-check", out _);
					return;
				}

				guard = BuildGuard(v, again, player);
			}

			FollowStatus st = _core.TickVerify(guard, out string detail);
			_verdictPolicy.OnStatus(st);
            ObserveHttp(v, st);
			if (st == FollowStatus.Aborted)
			{
				return; // terminal abort is logged via BridgeCore.onAbort with CommandId
			}

			if (FollowVerifier.IsTerminal(st))
			{
				Logger.LogWarning($"follow #{v.CommandId}: {detail}");
			}
			else if (st != _lastLoggedStatus)
			{
				Logger.LogInfo($"follow #{v.CommandId}: {detail}");
				_lastLoggedStatus = st;
			}
		}

		private VerifyGuard BuildGuard(FollowVerifier v, CompanionSetup setup, Player player)
		{
			CompanionAI ai = setup.GetComponent<CompanionAI>();
			Candidate fresh = StateProbe.BuildCandidate(setup, player != null ? player.transform : null);
			int duplicates = fresh.CompanionId.Length > 0 ? StateProbe.FindByIdInCache(fresh.CompanionId).Count : 0;

			return new VerifyGuard
			{
				SessionEpoch = _core.SessionEpoch,
				WorldUid = _core.WorldUid,
				InSession = _core.InSession,
				NpcInstanceId = setup.GetInstanceID(),
				NpcZdoId = StateProbe.GetZdoId(setup),
				CompanionId = fresh.CompanionId,
				OwnerOk = OwnerOk(fresh.Owner, v.PlayerId),
				InstanceValid = fresh.IsValid,
				InstanceAlive = fresh.IsAlive,
				DuplicateCount = duplicates,
				UniquenessFresh = _cacheGate.LastFrame == Time.frameCount,
				PlayerInstanceId = player != null ? player.GetInstanceID() : 0,
				PlayerId = player != null ? LocalOwnerId() : "",
				PlayerAlive = player != null && !player.IsDead(),
				FollowTargetHeld = ai != null && ai.GetFollowTarget() == _pinnedTargetGo,
				DistNow = player != null ? Vector3.Distance(player.transform.position, setup.transform.position) : -1f,
				NpcDisplacement = Vector3.Distance(_npcStartPos, setup.transform.position),
				NpcMovementTowardPlayer = NpcMovementTowardPlayer(setup.transform.position),
				PlayerDisplacement = player != null ? Vector3.Distance(_playerStartPos, player.transform.position) : 0f,
				ElapsedS = Time.unscaledTime - _followStart
			};
		}

		private float NpcMovementTowardPlayer(Vector3 npcPosNow)
		{
			Vector3 toPlayerAtCall = _playerStartPos - _npcStartPos;
			if (toPlayerAtCall.sqrMagnitude < 0.0001f)
			{
				return 0f;
			}

			return Vector3.Dot(npcPosNow - _npcStartPos, toPlayerAtCall.normalized);
		}

		private static bool OwnerOk(string owner, string localOwnerId)
		{
			string o = (owner ?? "").Trim();
			string l = (localOwnerId ?? "").Trim();
			return o.Length == 0 || string.Equals(o, l, StringComparison.Ordinal);
		}

		private static string LocalOwnerId()
		{
			Player player = Player.m_localPlayer;
			return player != null ? player.GetPlayerID().ToString(System.Globalization.CultureInfo.InvariantCulture) : "";
		}
	}
}
