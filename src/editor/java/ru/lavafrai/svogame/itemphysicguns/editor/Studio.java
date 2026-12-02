package ru.lavafrai.svogame.itemphysicguns.editor;

import com.google.gson.*;
import ru.lavafrai.svogame.itemphysicguns.pose.*;
import java.nio.file.*;
import java.util.*;

public final class Studio {
    static final Gson JSON = new GsonBuilder().disableHtmlEscaping().setPrettyPrinting().create();
    static final List<String> FIELDS = List.of("x","y","z","pitch","yaw","roll","scale");
    static final Path DEFAULT_PROFILES = Path.of("run/item-editor/poses.json");
    static final String HELP = """
        Item Pose Studio
          gui                                Open the standalone editor
          list [--filter TEXT]                List registry items and creative variants as JSON
          inspect HANDLE                     Show item ID, profile key and effective pose
          auto HANDLE                        Calculate a grounded pose and print it without saving
          render HANDLE --out FILE.png       Render a grounded item with its actual mod renderer
          set HANDLE --z -0.02 [--yaw 90]    Update selected pose fields
          copy SOURCE_HANDLE TARGET_HANDLE   Copy a pose to another item
          stop                               Stop the workspace's background renderer
        Options: --profiles PATH, --worker PATH, --width N, --height N,
                 --camera-yaw DEG, --elevation DEG, --zoom FACTOR.
        HANDLE can also be a registry ID followed by an SNBT compound.
        --scope item saves a default for all stacks of the target ID (set/copy).
        Pose fields: --x --y --z --pitch --yaw --roll --scale.
        Editor drafts are saved to run/item-editor/poses.json. Use --profiles to select another file.
        render accepts pose fields for a preview without writing the profile.
        """;
    public static void main(String[] args) {
        System.setOut(new java.io.PrintStream(System.out,true,java.nio.charset.StandardCharsets.UTF_8));
        try { execute(args); }
        catch (Exception e) {
            System.err.println("Item Pose Studio: " + e.getMessage());
            System.exit(2);
        }
    }

    private static void execute(String[] args) throws Exception {
        var positional = new ArrayList<String>(); var opts = new LinkedHashMap<String,String>();
        for (int i=0;i<args.length;i++) {
            if (args[i].startsWith("--")) {
                String name = args[i].substring(2);
                if (name.equals("help")) { System.out.print(HELP); return; }
                if (++i==args.length || args[i].startsWith("--")) throw new IllegalArgumentException("Missing value for --"+name);
                if (opts.put(name,args[i])!=null) throw new IllegalArgumentException("Duplicate --"+name);
            } else positional.add(args[i]);
        }
        String op = positional.isEmpty() ? "gui" : positional.remove(0);
        if (op.equals("help")) { System.out.print(HELP); return; }
        Path profiles = Path.of(opts.getOrDefault("profiles",DEFAULT_PROFILES.toString()));
        var worker = new WorkerClient(Path.of(opts.getOrDefault("worker","build/item-editor/worker.json")));
        var allowed = new HashSet<>(List.of("worker","profiles"));
        switch (op) {
            case "gui","inspect","stop" -> {}
            case "copy" -> allowed.add("scope");
            case "list" -> allowed.add("filter");
            case "auto" -> allowed.addAll(FIELDS);
            case "set" -> { allowed.addAll(FIELDS); allowed.add("scope"); }
            case "render" -> { allowed.addAll(FIELDS); allowed.addAll(List.of("out","width","height","camera-yaw","elevation","zoom")); }
            default -> throw new IllegalArgumentException("Unknown command "+op);
        }
        for (String key : opts.keySet()) if (!allowed.contains(key)) throw new IllegalArgumentException("Unexpected option --"+key);
        int count = switch (op) { case "inspect","set","render","auto" -> 1; case "copy" -> 2; default -> 0; };
        if (positional.size()!=count) throw new IllegalArgumentException("Expected "+count+" item handles for "+op);
        if (op.equals("gui")) { StudioWindow.open(worker,profiles); return; }
        if (op.equals("stop")) { worker.request(WorkerClient.op("stop")); return; }
        if (op.equals("render") && !opts.containsKey("out")) throw new IllegalArgumentException("Use --out FILE.png");
        if (op.equals("set") && FIELDS.stream().noneMatch(opts::containsKey)) throw new IllegalArgumentException("Specify at least one pose field");
        String scope = opts.getOrDefault("scope", "variant");
        if (!scope.equals("item") && !scope.equals("variant")) throw new IllegalArgumentException("Expected --scope item or variant");
        var entries = worker.list(false);
        if (op.equals("list")) {
            String filter=opts.getOrDefault("filter","").toLowerCase(Locale.ROOT);
            System.out.println(JSON.toJson(entries.stream().filter(e -> e.toString().toLowerCase(Locale.ROOT).contains(filter)).toList()));
            return;
        }
        var source = find(worker, entries, positional.get(0));
        var entry = op.equals("copy") ? find(worker, entries, positional.get(1)) : source;
        String key = scope.equals("item") ? entry.id() : entry.key();
        Pose pose = switch (op) {
            case "copy" -> PoseFile.update(profiles, key, entry.id(),
                table -> PoseTable.effective(table, source.key(), source.id()));
            case "set" -> PoseFile.update(profiles, key, entry.id(),
                table -> withOptions(PoseTable.effective(table, key, entry.id()), opts));
            default -> withOptions(PoseTable.effective(PoseFile.read(profiles), key, entry.id()), opts);
        };
        if (op.equals("auto")) pose = worker.autoPlace(entry.handle(), pose);
        if (op.equals("render")) {
            float zoom=Float.parseFloat(opts.getOrDefault("zoom","1"));
            float yaw=Float.parseFloat(opts.getOrDefault("camera-yaw","32"));
            float elevation=Float.parseFloat(opts.getOrDefault("elevation","22"));
            if (!Float.isFinite(zoom) || zoom<=0 || !Float.isFinite(yaw) || !Float.isFinite(elevation))
                throw new IllegalArgumentException("Invalid camera");
            var png=worker.render(entry.handle(),pose,Integer.parseInt(opts.getOrDefault("width","640")),
                Integer.parseInt(opts.getOrDefault("height","480")),yaw,elevation,zoom);
            Path out=Path.of(opts.get("out")).toAbsolutePath();
            Files.createDirectories(out.getParent()); Files.write(out,png);
        }
        var result=JSON.toJsonTree(entry).getAsJsonObject();
        result.add("pose",JSON.toJsonTree(pose));
        System.out.println(JSON.toJson(result));
    }

    private static Pose withOptions(Pose pose, Map<String, String> options) {
        var values = JSON.toJsonTree(pose).getAsJsonObject();
        for (String field : FIELDS) {
            if (options.containsKey(field)) values.addProperty(field, Float.parseFloat(options.get(field)));
        }
        return PoseTable.decode(values);
    }

    private static WorkerClient.Entry find(WorkerClient worker,List<WorkerClient.Entry> entries,String handle) throws Exception {
        for (var entry : entries) if (entry.handle().equals(handle)) return entry;
        return worker.resolve(handle);
    }
}
