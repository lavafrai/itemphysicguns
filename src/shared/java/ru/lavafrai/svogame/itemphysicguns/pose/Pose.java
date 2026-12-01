package ru.lavafrai.svogame.itemphysicguns.pose;

/** Local ItemPhysic axes, translation in blocks, XYZ rotations in degrees. */
public record Pose(float x, float y, float z, float pitch, float yaw, float roll, float scale) {
    public static final Pose IDENTITY = new Pose(0, 0, 0, 0, 0, 0, 1);
    public Pose {
        if (!Float.isFinite(x) || !Float.isFinite(y) || !Float.isFinite(z) ||
            !Float.isFinite(pitch) || !Float.isFinite(yaw) || !Float.isFinite(roll) ||
            !Float.isFinite(scale) || scale <= 0) throw new IllegalArgumentException("Expected finite pose values and positive scale");
    }
}
