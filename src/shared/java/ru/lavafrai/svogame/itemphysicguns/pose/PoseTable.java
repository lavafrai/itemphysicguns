package ru.lavafrai.svogame.itemphysicguns.pose;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import java.io.Reader;
import java.util.Map;
import java.util.TreeMap;

public final class PoseTable {
    private PoseTable() {}

    public static Map<String, Pose> read(Reader reader) {
        Map<String, Pose> poses = new TreeMap<>();
        for (var entry : JsonParser.parseReader(reader).getAsJsonObject().entrySet()) {
            poses.put(entry.getKey(), decode(entry.getValue().getAsJsonObject()));
        }
        return poses;
    }

    public static Pose decode(JsonObject o) {
        return new Pose(value(o, "x", 0), value(o, "y", 0), value(o, "z", 0),
            value(o, "pitch", 0), value(o, "yaw", 0), value(o, "roll", 0), value(o, "scale", 1));
    }

    private static float value(JsonObject o, String key, float fallback) {
        return o.has(key) ? o.get(key).getAsFloat() : fallback;
    }

    public static Pose effective(Map<String, Pose> poses, String key, String item) {
        return poses.getOrDefault(key, poses.getOrDefault(item, Pose.IDENTITY));
    }
}
