namespace MartinBridge
{
	/// <summary>
	/// Action-mode names for ZDO int HC_ActionMode.
	/// Ints verified in src/Companions/Companion/CompanionSetup.cs:88-112 (internal consts, mirrored here).
	/// </summary>
	public static class ModeNames
	{
		public static string Describe(int mode)
		{
			switch (mode)
			{
				case 0: return "Follow";
				case 1: return "GatherWood";
				case 2: return "GatherStone";
				case 3: return "GatherOre";
				case 4: return "Stay";
				case 5: return "Forage";
				case 6: return "Smelt";
				case 7: return "Hunt";
				case 8: return "Farm";
				case 9: return "Fish";
				case 15: return "RepairBuildings";
				case 16: return "Restock";
				case 17: return "Cook";
				default: return "Unknown(" + mode + ")";
			}
		}
	}
}
