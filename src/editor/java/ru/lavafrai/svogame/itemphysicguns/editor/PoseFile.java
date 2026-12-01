package ru.lavafrai.svogame.itemphysicguns.editor;

import com.google.gson.*;
import ru.lavafrai.svogame.itemphysicguns.pose.Pose;
import ru.lavafrai.svogame.itemphysicguns.pose.PoseTable;
import java.io.IOException;
import java.nio.channels.FileChannel;
import java.nio.file.*;
import java.util.*;
import java.util.function.Function;

final class PoseFile {
    private static final Gson JSON = new GsonBuilder().setPrettyPrinting().disableHtmlEscaping().create();
    private PoseFile() {}

    public static Map<String, Pose> read(Path file) throws IOException {
        if (Files.notExists(file)) return new TreeMap<>();
        try (var reader = Files.newBufferedReader(file)) {
            return PoseTable.read(reader);
        }
    }

    static synchronized Pose update(Path path, String key, String item,
                                    Function<Map<String, Pose>, Pose> change) throws IOException {
        Path file = path.toAbsolutePath();
        Files.createDirectories(file.getParent());
        // Lock a stable sibling: the JSON inode changes on atomic replacement.
        try (var channel = FileChannel.open(file.resolveSibling(file.getFileName() + ".lock"),
                StandardOpenOption.CREATE, StandardOpenOption.WRITE); var lock = channel.lock()) {
            var poses = read(file);
            Pose pose = change.apply(poses);
            var inherited = key.equals(item) ? Pose.IDENTITY : poses.getOrDefault(item, Pose.IDENTITY);
            if (pose.equals(inherited)) poses.remove(key); else poses.put(key, pose);
            Path tmp = Files.createTempFile(file.getParent(), "poses-", ".tmp");
            try {
                Files.writeString(tmp, JSON.toJson(poses) + "\n");
                try {
                    Files.move(tmp, file, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
                } catch (AtomicMoveNotSupportedException e) {
                    Files.move(tmp, file, StandardCopyOption.REPLACE_EXISTING);
                }
            } finally { Files.deleteIfExists(tmp); }
            return pose;
        }
    }
}
