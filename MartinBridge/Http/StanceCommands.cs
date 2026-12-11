using System;

namespace MartinBridge.Http
{
    // Pure command mapping for the three combat-stance orders. No Unity or
    // Companions dependencies (transport stays Unity-free); the stance values
    // mirror the internal CompanionSetup.Stance* constants
    // (CompanionSetup.cs:114-120): StanceBalanced=0, StancePassive=1 (no voice
    // command), StanceRanged=2, StanceMelee=3.
    public static class StanceCommands
    {
        private const int StanceBalanced = 0;
        private const int StanceRanged = 2;
        private const int StanceMelee = 3;

        public static int StanceFor(string command)
        {
            switch (command)
            {
                case "set_combat_mode_melee": return StanceMelee;
                case "set_combat_mode_balanced": return StanceBalanced;
                case "set_combat_mode_ranged": return StanceRanged;
                default: return -1;
            }
        }

        public static bool IsStance(string command) => StanceFor(command) >= 0;

        // Records the OCRS facade verdict without upgrading HTTP delivery to proof.
        // The facade call is a fact (invocation=called) in all four outcomes; the
        // adapter's read-back arrives as the observation (e.g. "stance_3").
        // APPLIED / ALREADY_ACTIVE / UNCONFIRMED end as completed/not_confirmed;
        // REJECTED ends refused. execution_verified stays false in the serializer.
        public static void RecordOutcome(HttpCommandStore store, string id, string facadeResult, string observation)
        {
            if (store == null || id == null) return;
            store.Called(id);
            if (observation != null) store.Observe(id, observation, observation, null);
            switch (facadeResult)
            {
                case "APPLIED":
                    store.Complete(id, "not_confirmed", "stance_applied");
                    break;
                case "ALREADY_ACTIVE":
                    store.Complete(id, "not_confirmed", "stance_already_active");
                    break;
                case "UNCONFIRMED":
                    store.Complete(id, "not_confirmed", "stance_unconfirmed");
                    break;
                case "REJECTED":
                    store.Refuse(id, "stance_rejected");
                    break;
                default:
                    store.Refuse(id, "internal_error");
                    break;
            }
        }
    }
}
