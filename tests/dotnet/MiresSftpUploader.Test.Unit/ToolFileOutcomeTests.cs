using System.Collections.Concurrent;
using System.Text.Json;
using Microsoft.Extensions.Logging.Abstractions;
using MiresSftpUploader.Core;
using MiresSftpUploader.Test.Support;

namespace MiresSftpUploader.Test.Unit;

/// <summary>The Manifest files a Run writes are MiresSftpUploader files: they get their own outcome but are not Source files.</summary>
[TestClass]
public sealed class ToolFileOutcomeTests
{
    private string _dir = "";

    [TestInitialize]
    public void Setup() => _dir = Directory.CreateTempSubdirectory("mires-toolfile-").FullName;

    [TestCleanup]
    public void Cleanup()
    {
        try { Directory.Delete(_dir, recursive: true); } catch (IOException) { }
    }

    private EngineSettings Settings(UploadStrategy strategy = UploadStrategy.Direct) => new()
    {
        RemoteRoot = "/upload",
        Destination = "sftp.example:22",
        UploadStrategy = strategy,
        WriteFlatManifest = true,
        Retry = new RetrySettings { MaxAttempts = 1, BaseDelay = TimeSpan.Zero, MaxDelay = TimeSpan.Zero },
        State = new StateSettings { AccessGroup = TestAccessGroup.Name, Path = Path.Combine(_dir, "data", "state.db") },
    };

    private sealed class Collector : IProgress<RunEvent>
    {
        public ConcurrentQueue<RunEvent> Events { get; } = new();
        public void Report(RunEvent value) => Events.Enqueue(value);
        public List<ToolFileOutcomeChanged> Tool => Events.OfType<ToolFileOutcomeChanged>().ToList();
    }

    private async Task<(RunResult Result, Collector Events)> Run(FakeRemote remote, RunOptions? options = null)
    {
        var events = new Collector();
        var result = await new Engine(remote, [new FakeSource("scans").Add("a.txt", "alpha")], Settings(), NullLogger<Engine>.Instance, TimeProvider.System)
            .RunAsync(options ?? new RunOptions(), events, CancellationToken.None);
        return (result, events);
    }

    [TestMethod]
    public async Task Both_Manifest_files_are_reported_Uploading_then_Succeeded_and_are_not_counted_as_files()
    {
        var (result, events) = await Run(new FakeRemote());

        foreach (var name in new[] { "manifest.json", "manifest.sha256" })
        {
            var outcomes = events.Tool.Where(e => e.RelativePath == name).Select(e => e.Outcome).ToArray();
            CollectionAssert.AreEqual(new[] { FileOutcome.Uploading, FileOutcome.Succeeded }, outcomes, name);
        }
        Assert.AreEqual("scans", events.Tool[0].Source);
        Assert.AreEqual(1, result.Count(FileOutcome.Succeeded), "only the Source file counts");
        Assert.IsFalse(events.Events.OfType<FileOutcomeChanged>().Any(e => e.RelativePath.StartsWith("manifest.")));
    }

    [TestMethod]
    public async Task A_Manifest_file_that_fails_to_upload_is_reported_Failed_with_the_reason()
    {
        var remote = new FakeRemote();
        remote.Inject(RemoteOperation.Upload, RemoteResult.Failed("disk full"), times: 5, pathContains: "manifest.sha256");

        var (result, events) = await Run(remote);

        Assert.AreEqual(FileOutcome.Succeeded, events.Tool.Last(e => e.RelativePath == "manifest.json").Outcome);
        var flat = events.Tool.Last(e => e.RelativePath == "manifest.sha256");
        Assert.AreEqual(FileOutcome.Failed, flat.Outcome);
        StringAssert.Contains(flat.Reason, "disk full");
        Assert.AreEqual(ExitCodes.SomeFilesFailed, result.ExitCode, "the exit code is what it was before");
        Assert.AreEqual(0, result.Count(FileOutcome.Failed), "a failed Manifest is not a failed Source file");
    }

    [TestMethod]
    public async Task The_JSON_Report_lists_the_Manifest_files_apart_from_the_Source_files()
    {
        var path = Path.Combine(_dir, "report.json");

        await Run(new FakeRemote(), new RunOptions { ReportPath = path });

        using var document = JsonDocument.Parse(await File.ReadAllTextAsync(path));
        CollectionAssert.AreEqual(new[] { "a.txt" },
            document.RootElement.GetProperty("files").EnumerateArray().Select(f => f.GetProperty("path").GetString()).ToArray());
        var tool = document.RootElement.GetProperty("toolFiles").EnumerateArray().ToList();
        CollectionAssert.AreEqual(new[] { "manifest.json", "manifest.sha256" }, tool.Select(f => f.GetProperty("path").GetString()).ToArray());
        Assert.IsTrue(tool.All(f => f.GetProperty("outcome").GetString() == "Succeeded" && f.GetProperty("source").GetString() == "scans"));
    }

    [TestMethod]
    public async Task The_CSV_Report_marks_each_row_as_a_Source_file_or_a_Tool_file()
    {
        var path = Path.Combine(_dir, "report.csv");

        await Run(new FakeRemote(), new RunOptions { ReportPath = path, ReportFormat = ReportFormat.Csv });

        var lines = (await File.ReadAllTextAsync(path)).Split("\r\n", StringSplitOptions.RemoveEmptyEntries);
        StringAssert.EndsWith(lines[0], ",UploadMs,Kind");
        Assert.AreEqual(1, lines.Count(l => l.EndsWith(",Source")));
        Assert.AreEqual(2, lines.Count(l => l.EndsWith(",Tool")));
        Assert.IsTrue(lines.Any(l => l.Contains(",manifest.sha256,Succeeded,") && l.EndsWith(",Tool")));
    }

    [TestMethod]
    public async Task When_the_stable_name_is_refused_the_run_stamped_names_are_the_ones_reported()
    {
        var remote = new FakeRemote { WriteOnly = true };
        var settings = Settings();
        await new Engine(remote, [new FakeSource("scans").Add("a.txt", "alpha")], settings, NullLogger<Engine>.Instance, TimeProvider.System)
            .RunAsync(new RunOptions(), new Progress<RunEvent>(), CancellationToken.None);
        var events = new Collector();

        var second = await new Engine(remote, [new FakeSource("scans").Add("a.txt", "alpha").Add("b.txt", "beta")], settings, NullLogger<Engine>.Instance, TimeProvider.System)
            .RunAsync(new RunOptions(), events, CancellationToken.None);

        var succeeded = events.Tool.Where(e => e.Outcome == FileOutcome.Succeeded).Select(e => e.RelativePath).ToArray();
        CollectionAssert.AreEqual(new[] { $"manifest.{second.RunId}.json", $"manifest.{second.RunId}.sha256" }, succeeded);
        Assert.IsFalse(events.Tool.Any(e => e.Outcome == FileOutcome.Failed), "the refused stable attempt is not a failure");
        Assert.AreEqual(FileOutcome.Skipped, events.Tool.Last(e => e.RelativePath == "manifest.json").Outcome);
    }
}
