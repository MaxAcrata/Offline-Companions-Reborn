namespace MartinBridge
{
	/// <summary>
	/// Refresh policy for the companion cache (CODEX_STAGE_A0_REVIEW_REV2.md R2-4):
	/// every scan goes through this gate — interval-based AND frame-deduplicated.
	/// A forced refresh (probe / pre-command) is allowed, but never a second scan
	/// in the same frame. The interval restarts from the actual scan.
	/// </summary>
	public sealed class RefreshGate
	{
		private readonly float _intervalS;
		private float _lastRefreshS = float.NegativeInfinity;
		private int _lastFrame = int.MinValue;

		public RefreshGate(float intervalS)
		{
			_intervalS = intervalS >= 0.05f ? intervalS : 0.05f;
		}

		public float IntervalS => _intervalS;

		public float LastRefreshS => _lastRefreshS;

		public int LastFrame => _lastFrame;

		public bool ShouldRefresh(float nowS, int frame, bool force = false)
		{
			// One scan per frame at most — even for forced refreshes.
			if (frame == _lastFrame)
			{
				return false;
			}

			if (force || nowS - _lastRefreshS >= _intervalS)
			{
				_lastRefreshS = nowS;
				_lastFrame = frame;
				return true;
			}

			return false;
		}
	}
}
