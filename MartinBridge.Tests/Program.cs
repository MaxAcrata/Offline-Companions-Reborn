using System;
using System.Collections.Generic;
using System.IO;
using System.Text.RegularExpressions;

namespace MartinBridge.Tests
{
	/// <summary>
	/// Zero-dependency checks for Stage A-0: pure binding/verification logic plus a smoke scan
	/// that the plugin sources stay inside the declared constraints (no reflection / Harmony /
	/// HTTP / ZDO writes). Exit code 0 = all checks passed.
	/// </summary>
	public static class Program
	{
		private static int _failures;
		private static int _passed;

		public static int Main(string[] args)
		{
			Console.WriteLine("MartinBridge Stage A-0 automatic checks");
			Console.WriteLine("========================================");

			BinderTests();
			VerifierTests();
			ModeNameTests();
			ConstraintScan(args);

			Console.WriteLine("========================================");
			Console.WriteLine($"passed: {_passed}, failed: {_failures}");
			return _failures == 0 ? 0 : 1;
		}

		private static void Check(string name, bool condition, string detail = "")
		{
			if (condition)
			{
				_passed++;
				Console.WriteLine($"[PASS] {name}");
			}
			else
			{
				_failures++;
				Console.WriteLine($"[FAIL] {name}{(detail.Length > 0 ? " — " + detail : "")}");
			}
		}

		private static Candidate Cand(string id, string name, string owner, bool alive = true, float dist = 5f)
		{
			return new Candidate { CompanionId = id, Name = name, Owner = owner, IsAlive = alive, DistanceToPlayer = dist };
		}

		private static void BinderTests()
		{
			Console.WriteLine("-- MartinBinder --");
			const string owner = "12345";

			BindResult r = MartinBinder.Evaluate(
				new List<Candidate> { Cand("id-A", "Martin", owner) }, "", "Martin", owner);
			Check("single owned match -> Bound", r.State == BindState.Bound && r.CompanionId == "id-A", r.State.ToString());

			r = MartinBinder.Evaluate(
				new List<Candidate> { Cand("id-B", "Martin", "") }, "", "Martin", owner);
			Check("empty owner treated as local -> Bound", r.State == BindState.Bound && r.CompanionId == "id-B", r.State.ToString());

			r = MartinBinder.Evaluate(
				new List<Candidate> { Cand("id-C", "Martin", "999") }, "", "Martin", owner);
			Check("foreign owner -> OwnerMismatch (refuse)", r.State == BindState.OwnerMismatch, r.State.ToString());

			r = MartinBinder.Evaluate(
				new List<Candidate> { Cand("id-1", "Martin", owner, dist: 3f), Cand("id-2", "Martin", owner, dist: 9f) },
				"", "Martin", owner);
			Check("two owned matches -> Ambiguous (refuse, no nearest-pick)", r.State == BindState.Ambiguous, r.State.ToString());

			r = MartinBinder.Evaluate(new List<Candidate>(), "", "Martin", owner);
			Check("no candidates -> NotLoaded", r.State == BindState.NotLoaded, r.State.ToString());

			r = MartinBinder.Evaluate(
				new List<Candidate> { Cand("", "Martin", owner) }, "", "Martin", owner);
			Check("name match without permanent id -> NameMatchWithoutId (refuse)", r.State == BindState.NameMatchWithoutId, r.State.ToString());

			r = MartinBinder.Evaluate(
				new List<Candidate> { Cand("id-A", "Martin", owner, alive: false) }, "id-A", "Martin", owner);
			Check("bound id dead -> Dead, id kept for resurrect", r.State == BindState.Dead && r.CompanionId == "id-A", r.State.ToString());

			r = MartinBinder.Evaluate(
				new List<Candidate> { Cand("id-A", "Martin", owner) }, "id-A", "Martin", owner);
			Check("bound id re-found alive -> Bound", r.State == BindState.Bound && r.CompanionId == "id-A", r.State.ToString());

			r = MartinBinder.Evaluate(
				new List<Candidate> { Cand("id-Z", "Bjorn", owner) }, "id-A", "Martin", owner);
			Check("bound id missing -> BoundMissing (refuse)", r.State == BindState.BoundMissing && r.CompanionId == "", r.State.ToString());

			r = MartinBinder.Evaluate(
				new List<Candidate> { Cand("id-A", "  martin ", owner) }, "", "MaRtIn", owner);
			Check("name match ignores case and trims", r.State == BindState.Bound && r.CompanionId == "id-A", r.State.ToString());

			r = MartinBinder.Evaluate(
				new List<Candidate> { Cand("id-A", "Martin", owner), Cand("id-F", "Martin", "999", dist: 1f) },
				"", "Martin", owner);
			Check("one owned + one foreign -> Bound (owner disambiguates)", r.State == BindState.Bound && r.CompanionId == "id-A", r.State.ToString());

			r = MartinBinder.Evaluate(
				new List<Candidate> { Cand("id-A", "Martin", owner) }, "id-A", "OtherName", owner);
			Check("bound id wins even if name hint is stale", r.State == BindState.Bound && r.CompanionId == "id-A", r.State.ToString());
		}

		private static void VerifierTests()
		{
			Console.WriteLine("-- FollowVerifier --");

			var v = new FollowVerifier(10f, 10f, 2f);
			FollowOutcome o = v.Submit(8f, 2.5f, 3f, out string detail);
			Check("NPC displacement >= threshold -> Confirmed", o == FollowOutcome.Confirmed, detail);

			v = new FollowVerifier(10f, 5f, 2f);
			o = v.Submit(10f, 0.1f, 6f, out detail);
			Check("no NPC movement within window -> NotConfirmed", o == FollowOutcome.NotConfirmed, detail);

			v = new FollowVerifier(10f, 5f, 2f);
			o = v.Submit(10f, 0.1f, 2f, out detail);
			Check("still inside window -> Pending", o == FollowOutcome.Pending, detail);

			// The player walked to the companion: distance drops but the NPC did not move.
			v = new FollowVerifier(10f, 5f, 2f);
			o = v.Submit(1f, 0.2f, 3f, out detail);
			Check("distance drop WITHOUT NPC movement -> not success", o != FollowOutcome.Confirmed, detail);
		}

		private static void ModeNameTests()
		{
			Console.WriteLine("-- ModeNames --");
			Check("mode 0 = Follow", ModeNames.Describe(0) == "Follow");
			Check("mode 1 = GatherWood", ModeNames.Describe(1) == "GatherWood");
			Check("mode 17 = Cook", ModeNames.Describe(17) == "Cook");
			Check("unknown mode stays explicit", ModeNames.Describe(42) == "Unknown(42)", ModeNames.Describe(42));
		}

		private static void ConstraintScan(string[] args)
		{
			Console.WriteLine("-- constraint smoke scan (plugin sources) --");
			string srcDir = args.Length > 0 ? args[0] : FindPluginSourceDir();
			if (srcDir == null || !Directory.Exists(srcDir))
			{
				Check("plugin source dir found", false, "pass the dir as the first argument");
				return;
			}

			string[] files = Directory.GetFiles(srcDir, "*.cs", SearchOption.TopDirectoryOnly);
			Check("plugin source files found", files.Length >= 5, $"{files.Length} files in {srcDir}");

			string[] forbidden = { "System.Reflection", "BindingFlags", "HarmonyLib", "HarmonyPatch", "HttpListener", "System.Net.Sockets", "NamedPipe" };
			var zdoWrite = new Regex(@"GetZDO\(\)\s*\??\s*\.\s*Set\s*\(", RegexOptions.Compiled);

			foreach (string file in files)
			{
				string text = File.ReadAllText(file);
				string name = Path.GetFileName(file);
				foreach (string token in forbidden)
				{
					Check($"{name}: no '{token}'", text.IndexOf(token, StringComparison.Ordinal) < 0);
				}

				Check($"{name}: no ZDO writes (GetZDO().Set)", !zdoWrite.IsMatch(text));
			}
		}

		private static string FindPluginSourceDir()
		{
			var dir = new DirectoryInfo(AppContext.BaseDirectory);
			while (dir != null)
			{
				string candidate = Path.Combine(dir.FullName, "MartinBridge");
				if (File.Exists(Path.Combine(candidate, "MartinBridgePlugin.cs")))
				{
					return candidate;
				}

				dir = dir.Parent;
			}

			return null;
		}
	}
}
