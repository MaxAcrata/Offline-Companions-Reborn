namespace MartinBridge
{
	/// <summary>
	/// Pre-command decision (CODEX_STAGE_A0_REVIEW.md §3): commands need a fresh, fully
	/// re-validated Bound result and a living local player — never a stale probe snapshot.
	/// </summary>
	public static class CommandGate
	{
		public static bool AllowCommand(BindResult bind, bool playerAlive, bool worldStable, out string reason)
		{
			if (bind == null)
			{
				reason = "no bind result";
				return false;
			}

			if (!worldStable)
			{
				reason = "world/session changed — explicit reset or re-validation required";
				return false;
			}

			if (!playerAlive)
			{
				reason = "local player missing or dead";
				return false;
			}

			if (bind.State != BindState.Bound)
			{
				reason = "resolver state=" + bind.State + " (" + bind.Detail + ")";
				return false;
			}

			reason = "fresh validation ok";
			return true;
		}
	}
}
