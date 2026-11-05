namespace MartinBridge
{
	/// <summary>
	/// Decides when a verdict-grade freshness re-check (forced cache scan) is allowed.
	/// Shared by the plugin and the scan-count tests (CODEX_STAGE_A0_ACCEPTANCE_REV4.md A4-2):
	/// - ONE forced upgrade scan per command (before the first ApproachObserved);
	/// - ONE forced scan at the final verdict tick;
	/// - the final tick is driven by the verifier's EFFECTIVE window (normalized once),
	///   never by a raw config value of 0/negative that would force a scan every frame;
	/// - after ApproachObserved was reached, stale ticks honestly demote the current state
	///   to Indeterminate (A4-1) WITHOUT triggering per-frame scans — routine interval
	///   scans may restore ApproachObserved on their own.
	/// </summary>
	public sealed class VerdictPolicy
	{
		private bool _approachEverObserved;
		private bool _upgradeScanDone;

		public bool NeedsFreshness(FollowStatus status, bool approaching)
		{
			return approaching && status != FollowStatus.ApproachObserved;
		}

		public bool ShouldForceScan(FollowStatus status, bool approaching, float elapsedS, float effectiveWindowS)
		{
			// Final verdict (timeout) uses the SAME effective window as the verifier (A4-2).
			if (elapsedS > effectiveWindowS)
			{
				return true;
			}

			// One forced upgrade attempt per command — enough to make a first verdict fresh.
			if (approaching && !_approachEverObserved && !_upgradeScanDone)
			{
				_upgradeScanDone = true;
				return true;
			}

			return false;
		}

		public void OnStatus(FollowStatus status)
		{
			if (status == FollowStatus.ApproachObserved)
			{
				_approachEverObserved = true;
			}
		}

		public void Reset()
		{
			_approachEverObserved = false;
			_upgradeScanDone = false;
		}
	}
}
