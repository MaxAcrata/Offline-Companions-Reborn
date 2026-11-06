using System;
using System.Collections.Generic;

namespace MartinBridge
{
	public enum SessionEvent
	{
		None,
		Started,
		WorldChanged,
		Lost
	}

	public sealed class StartCommandRequest
	{
		public IReadOnlyList<Candidate> Candidates;
		public string ExpectedName = "";
		public string LocalOwner = "";
		public bool PlayerAlive;

		/// <summary>Ignored: the core validates its OWN session state (R3-4).</summary>
		public bool InSession;

		/// <summary>Cross-checked against the core's world uid; mismatch refuses the command (R3-4).</summary>
		public long WorldUid;
		public int PlayerInstanceId;
		public string PlayerId = "";
		public int NpcInstanceId;
		public string NpcZdoId = "";
		public float DistAtCall;
		public float WindowS = 10f;
		public float MovementMinM = 1f;
		public float CloseGainM = 2f;
	}

	public sealed class CommandOutcome
	{
		public bool Started;
		public string CommandId = "";
		public string Refusal = "";
		public BindResult Fresh;
	}

	/// <summary>
	/// Pure state machine behind MartinBridgePlugin (CODEX_STAGE_A0_REVIEW_REV2.md R2-2/R2-3):
	/// sticky binding + persistence hook, session lifecycle (ZNet=null / uid=0 / re-enter),
	/// command start with instance pinning, and guard-driven verification ticks.
	/// The Unity shell (plugin) only feeds facts and executes the one public call;
	/// all decisions live here so tests exercise the real flow.
	/// </summary>
	public sealed class BridgeCore
	{
		private readonly Action<string> _persist;
		private readonly Action<string> _onAbort;
		private int _cmdSeq;

		public BridgeCore(Action<string> persist = null, Action<string> onAbort = null)
		{
			_persist = persist;
			_onAbort = onAbort;
		}

		public string BoundId { get; private set; } = "";
		public bool EverBound { get; private set; }
		public int SessionEpoch { get; private set; }
		public long WorldUid { get; private set; }
		public bool InSession => WorldUid != 0;
		public FollowVerifier Active { get; private set; }
		public BindState LastState { get; private set; } = BindState.NotLoaded;
		public string LastDetail { get; private set; } = "";

		/// <summary>Awake: restore a persisted sticky id (permanent identity, NOT session identity).</summary>
		public void Restore(string persistedId)
		{
			BoundId = (persistedId ?? "").Trim();
			EverBound = BoundId.Length > 0;
		}

		/// <summary>ProbeAndLog core: evaluate + apply sticky result.</summary>
		public BindResult Probe(IReadOnlyList<Candidate> candidates, string expectedName, string localOwner)
		{
			BindResult r = Evaluate(candidates, expectedName, localOwner);
			ApplyBind(r);
			LastState = r.State;
			LastDetail = r.Detail;
			return r;
		}

		/// <summary>F10: explicit reset — clear sticky id, re-enable name matching, abort active observation.</summary>
		public void Reset(string reason)
		{
			if (Active != null)
			{
				AbortActive("binding reset: " + reason, out _);
			}

			Active = null;
			BoundId = "";
			EverBound = false;
			_persist?.Invoke("");
			LastState = BindState.NotLoaded;
			LastDetail = "explicit reset (" + reason + ")";
		}

		/// <summary>
		/// Session watch (R2-3): leaving the world (ZNet=null / uid=0) LOSES the session and
		/// aborts active verification; re-entering — even the SAME world — starts a NEW epoch.
		/// The permanent Martin identity (BoundId) is independent of the session identity.
		/// </summary>
		public SessionEvent UpdateSession(bool netPresent, long worldUid)
		{
			if (!netPresent || worldUid == 0)
			{
				if (WorldUid != 0)
				{
					WorldUid = 0;
					SessionEpoch++;
					AbortActive("session lost (left the world / main menu)", out _);
					return SessionEvent.Lost;
				}

				return SessionEvent.None;
			}

			if (WorldUid == 0)
			{
				WorldUid = worldUid;
				SessionEpoch++;
				return SessionEvent.Started;
			}

			if (worldUid != WorldUid)
			{
				WorldUid = worldUid;
				SessionEpoch++;
				AbortActive("world changed to uid " + worldUid, out _);
				return SessionEvent.WorldChanged;
			}

			return SessionEvent.None;
		}

        /// <summary>Invalidate queued/active session evidence if the local player object changes
        /// while the network layer still exposes the same world UID (fast reload/respawn).</summary>
        public void AdvanceSessionEpoch(string reason)
        {
            if (!InSession) return;
            SessionEpoch++;
            AbortActive(reason, out _);
        }

		/// <summary>
		/// F9 core: fresh evaluation + CommandGate + pinned verification record.
		/// Never trusts a stale probe snapshot. Supersedes (aborts) a previous active verification.
		/// </summary>
		public CommandOutcome TryStartCommand(StartCommandRequest req)
		{
			var outcome = new CommandOutcome();

			// R3-4: the core trusts its OWN session state, never the request fields.
			if (!InSession)
			{
				outcome.Refusal = "core is not in a game session";
				return outcome;
			}

			if (req.WorldUid != WorldUid)
			{
				outcome.Refusal = "world uid mismatch (request " + req.WorldUid + " vs core " + WorldUid + ")";
				return outcome;
			}

			BindResult fresh = Evaluate(req.Candidates, req.ExpectedName, req.LocalOwner);
			outcome.Fresh = fresh;

			if (!CommandGate.AllowCommand(fresh, req.PlayerAlive, InSession, out string why))
			{
				outcome.Refusal = why;
				return outcome;
			}

			// Fresh result carries the id (possibly a new initial pick right after F10 reset).
			if (fresh.CompanionId != BoundId)
			{
				ApplyBind(fresh);
			}

			if (Active != null && !FollowVerifier.IsTerminal(Active.Status))
			{
				AbortActive("superseded by new command", out _);
			}

			string cmdId = "cmd-" + ++_cmdSeq;
			Active = new FollowVerifier(
				cmdId, BoundId, WorldUid, SessionEpoch, req.PlayerId,
				req.NpcInstanceId, req.NpcZdoId, req.PlayerInstanceId,
				req.DistAtCall, req.WindowS, req.MovementMinM, req.CloseGainM);

			outcome.Started = true;
			outcome.CommandId = cmdId;
			return outcome;
		}

		/// <summary>One observation tick with full guards (R2-1..R2-3).</summary>
		public FollowStatus TickVerify(VerifyGuard g, out string detail)
		{
			if (Active == null)
			{
				detail = "no active verification";
				return FollowStatus.Aborted;
			}

			FollowStatus s = Active.SubmitGuarded(g, out detail);
			if (s == FollowStatus.Aborted && detail.StartsWith("ABORTED:", StringComparison.Ordinal))
			{
				EmitAbort(Active, detail);
			}

			if (FollowVerifier.IsTerminal(s))
			{
				Active = null;
			}

			return s;
		}

		public FollowStatus AbortActive(string reason, out string detail)
		{
			if (Active == null)
			{
				detail = "no active verification";
				return FollowStatus.Aborted;
			}

			FollowStatus s = Active.Abort(reason, out detail);
			if (s == FollowStatus.Aborted && detail.StartsWith("ABORTED:", StringComparison.Ordinal))
			{
				EmitAbort(Active, detail);
			}

			Active = null;
			return s;
		}

		/// <summary>R3-3: every terminal ABORTED is reported with CommandId and reason.</summary>
		private void EmitAbort(FollowVerifier v, string detail)
		{
			_onAbort?.Invoke("#" + v.CommandId + " " + detail);
		}

		private BindResult Evaluate(IReadOnlyList<Candidate> candidates, string expectedName, string localOwner)
		{
			bool allowNameBind = BoundId.Length == 0 && !EverBound;
			return MartinBinder.Evaluate(candidates, BoundId, expectedName, localOwner, allowNameBind);
		}

		private void ApplyBind(BindResult r)
		{
			if (r.CompanionId.Length == 0)
			{
				return;
			}

			bool changed = r.CompanionId != BoundId;
			BoundId = r.CompanionId;
			EverBound = true;
			if (changed)
			{
				_persist?.Invoke(BoundId);
			}
		}
	}
}
