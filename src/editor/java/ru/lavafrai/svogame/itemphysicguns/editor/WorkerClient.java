package ru.lavafrai.svogame.itemphysicguns.editor;

import com.google.gson.*;
import ru.lavafrai.svogame.itemphysicguns.pose.Pose;
import java.awt.image.BufferedImage;
import java.awt.image.DataBufferInt;
import java.io.*;
import java.net.*;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.channels.FileChannel;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.TimeUnit;

final class WorkerClient {
    private final Path spec, address, log;
    WorkerClient(Path spec) {
        this.spec = spec.toAbsolutePath();
        address = this.spec.resolveSibling("endpoint.json");
        log = this.spec.resolveSibling("worker.log");
    }

    Path modDirectory() throws IOException {
        try (var reader = Files.newBufferedReader(spec)) {
            return Path.of(new Gson().fromJson(reader, WorkerLaunch.Spec.class).modDirectory());
        }
    }

    private JsonObject endpoint() throws IOException {
        if (!Files.isRegularFile(address)) return null;
        var ep = JsonParser.parseString(Files.readString(address)).getAsJsonObject();
        return ProcessHandle.of(ep.get("pid").getAsLong()).filter(ProcessHandle::isAlive)
            .filter(process -> !ep.has("started") || process.info().startInstant()
                .map(time -> time.toEpochMilli() == ep.get("started").getAsLong()).orElse(false))
            .isPresent() ? ep : null;
    }

    private JsonObject ready() throws Exception {
        if (!Files.isRegularFile(spec)) throw new IOException("Build the workspace renderer with gradlew itemEditorJar first: " + spec);
        synchronized (WorkerClient.class) {
            try (var ch = FileChannel.open(spec.resolveSibling("startup.lock"),StandardOpenOption.CREATE,StandardOpenOption.WRITE);
                    var lock = ch.lock()) {
                byte[] contents = Files.readAllBytes(spec);
                String signature = HexFormat.of().formatHex(java.security.MessageDigest.getInstance("SHA-256").digest(contents));
                var old = endpoint();
                if (old != null) {
                    if (old.has("signature") && signature.equals(old.get("signature").getAsString())) return old;
                    request(op("stop"));
                    ProcessHandle.of(old.get("pid").getAsLong()).ifPresent(p -> p.onExit().orTimeout(30,TimeUnit.SECONDS).join());
                }
                var launch = new Gson().fromJson(new String(contents,StandardCharsets.UTF_8),WorkerLaunch.Spec.class);
                Path dir = Path.of(launch.directory());
                disableFlag(dir.resolve("config/fml.toml"), "", "earlyWindowControl");
                disableFlag(dir.resolve("config/forge-client.toml"), "client", "showLoadWarnings");
                List<String> args = new ArrayList<>();
                args.add("-Ditemstudio.address="+address);
                args.add("-Ditemstudio.signature="+signature);
                args.addAll(launch.arguments());
                Path argFile = spec.resolveSibling("worker.args");
                var lines = args.stream().map(a -> "\"" + a.replace("\\","\\\\").replace("\"","\\\"") + "\"").toList();
                // The Java 17 launcher decodes @files with the platform encoding.
                Files.write(argFile,lines,java.nio.charset.Charset.defaultCharset());
                ProcessBuilder builder = new ProcessBuilder(launch.java(),"@"+argFile).directory(dir.toFile())
                    .redirectErrorStream(true).redirectOutput(log.toFile());
                builder.environment().put("MOD_CLASSES",launch.modClasses());
                builder.environment().put("ALSOFT_DRIVERS","null");
                long started = System.currentTimeMillis();
                var proc = builder.start();
                Path crashes = dir.resolve("crash-reports");
                long deadline = System.nanoTime()+TimeUnit.MINUTES.toNanos(4);
                while (proc.isAlive() && System.nanoTime()<deadline) {
                    var current = endpoint();
                    if (current != null && current.get("pid").getAsLong()==proc.pid()) return current;
                    if (Files.isDirectory(crashes)) try (var files=Files.list(crashes)) {
                        if (files.anyMatch(p -> p.toFile().lastModified() >= started)) break;
                    }
                    Thread.sleep(200);
                }
                if (proc.isAlive()) proc.destroy();
                throw new IOException("Render worker failed to start. See " + log);
            }
        }
    }

    // Both files belong to the isolated worker instance. Forge continues logging warnings.
    private static void disableFlag(Path path, String section, String key) throws IOException {
        Files.createDirectories(path.getParent());
        String text = Files.exists(path) ? Files.readString(path) : "";
        var setting = java.util.regex.Pattern.compile("(?m)^[ \\t]*" + key + "[ \\t]*=.*$").matcher(text);
        String value = key + " = false";
        if (setting.find()) text = setting.replaceFirst(value);
        else if (section.isEmpty()) text = value + "\n" + text;
        else {
            String header = "[" + section + "]";
            text = text.contains(header) ? text.replace(header,header+"\n"+value) : text+"\n"+header+"\n"+value+"\n";
        }
        Files.writeString(path,text);
    }

    byte[] request(JsonObject request) throws Exception {
        var ep = request.get("op").getAsString().equals("stop") ? endpoint() : ready();
        if (ep == null) return new byte[0];
        try (var socket = new Socket()) {
            socket.connect(new InetSocketAddress("127.0.0.1",ep.get("port").getAsInt()),5000);
            socket.setSoTimeout(75000);
            socket.setTcpNoDelay(true);
            var out = new DataOutputStream(new BufferedOutputStream(socket.getOutputStream()));
            byte[] data = request.toString().getBytes(StandardCharsets.UTF_8);
            out.writeUTF(ep.get("token").getAsString());
            out.writeInt(data.length); out.write(data); out.flush();
            var in = new DataInputStream(socket.getInputStream());
            boolean ok = in.readBoolean();
            int length = in.readInt();
            if (length<0 || length>128*1024*1024) throw new IOException("Invalid response size " + length);
            byte[] result = new byte[length];
            in.readFully(result);
            if (!ok) throw new IOException(new String(result,StandardCharsets.UTF_8));
            return result;
        }
    }

    record Entry(String handle, String key, String id, String name) {
        @Override public String toString() { return name + "   " + handle; }
    }

    List<Entry> list(boolean refresh) throws Exception {
        byte[] data = request(op(refresh ? "refresh" : "list"));
        return Arrays.asList(new Gson().fromJson(new String(data,StandardCharsets.UTF_8),Entry[].class));
    }

    static JsonObject op(String name) {
        var req = new JsonObject(); req.addProperty("op",name); return req;
    }
    Entry resolve(String input) throws Exception {
        var req = op("resolve");
        req.addProperty("handle",input);
        return new Gson().fromJson(new String(request(req),StandardCharsets.UTF_8),Entry.class);
    }
    Pose autoPlace(String handle, Pose pose) throws Exception {
        var req = op("auto");
        req.addProperty("handle", handle);
        req.add("pose", Studio.JSON.toJsonTree(pose));
        return Studio.JSON.fromJson(new String(request(req), StandardCharsets.UTF_8), Pose.class);
    }

    byte[] render(String handle, Pose pose, int width, int height,
                  float yaw, float elevation, float zoom) throws Exception {
        return request(frameRequest("render",handle,pose,width,height,yaw,elevation,zoom));
    }

    BufferedImage preview(String handle, Pose pose, int width, int height, float yaw, float elevation, float zoom) throws Exception {
        byte[] bytes = request(frameRequest("preview",handle,pose,width,height,yaw,elevation,zoom));
        if (bytes.length != 4 * width * height) throw new IOException("Incomplete viewport frame");
        var image = new BufferedImage(width,height,BufferedImage.TYPE_INT_RGB);
        int[] pixels = ((DataBufferInt)image.getRaster().getDataBuffer()).getData();
        var source = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN).asIntBuffer();
        for (int y=height-1; y>=0; y--) source.get(pixels,y*width,width);
        return image;
    }

    private JsonObject frameRequest(String operation, String handle, Pose pose, int width, int height,
                                    float yaw, float elevation, float zoom) {
        var req=op(operation);
        req.addProperty("handle",handle); req.add("pose",new Gson().toJsonTree(pose));
        req.addProperty("width",width); req.addProperty("height",height);
        req.addProperty("yaw",yaw); req.addProperty("elevation",elevation); req.addProperty("zoom",zoom);
        return req;
    }
}
