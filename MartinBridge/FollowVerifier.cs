namespace MartinBridge
{
	public enum FollowOutcome
	{
		Pending,
		Confirmed,
		NotConfirmed
	}

	/// <summary>
	/// Movement confirmation for the follow command (Stage A-0 requirement 4).
	/// A call is NEVER success by itself — only real NPC movement confirms it.
	/// Distance-to-player alone is not evidence: the player may be the one who moved.
	/// </summary>
	public sealed class FollowVerifier
	{
		private readonly float _windowS;
		private readonly float _displacementM;
		private readonly float _distAtCall;

		public FollowVerifier(float distAtCall, float windowS, float displacementM)
		{
			_distAtCall = distAtCall;
			_windowS = windowS > 0f ? windowS : 10f;
			_displacementM = displacementM > 0f ? displacementM : 2f;
		}

		/// <param name="distNow">Distance companion→player at this sample.</param>
		/// <param name="companionDisplacement">How far the companion itself moved since the call.</param>
		/// <param name="elapsedS">Seconds since the call.</param>
		public FollowOutcome Submit(float distNow, float companionDisplacement, float elapsedS, out string detail)
		{
			if (companionDisplacement >= _displacementM)
			{
				detail = "companion moved " + companionDisplacement.ToString("F1") + " m in " + elapsedS.ToString("F1")
					+ " s (distance to player " + _distAtCall.ToString("F1") + " -> " + distNow.ToString("F1") + " m)";
				return FollowOutcome.Confirmed;
			}

			if (elapsedS > _windowS)
			{
				detail = "no NPC movement within " + _windowS.ToString("F1") + " s: displacement "
					+ companionDisplacement.ToString("F1") + " m, distance to player " + _distAtCall.ToString("F1")
					+ " -> " + distNow.ToString("F1") + " m. Call NOT counted as successful";
				return FollowOutcome.NotConfirmed;
			}

			detail = "elapsed " + elapsedS.ToString("F1") + " s, displacement " + companionDisplacement.ToString("F1") + " m — awaiting movement";
			return FollowOutcome.Pending;
		}
	}
}
