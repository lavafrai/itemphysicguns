package ru.lavafrai.svogame.itemphysicguns;

import com.mojang.blaze3d.pipeline.RenderTarget;
import com.mojang.blaze3d.pipeline.TextureTarget;
import com.mojang.blaze3d.platform.GlStateManager;
import com.mojang.blaze3d.systems.RenderSystem;
import com.mojang.blaze3d.vertex.PoseStack;
import com.mojang.blaze3d.vertex.VertexSorting;
import com.mojang.math.Axis;
import net.minecraft.client.Minecraft;
import net.minecraft.client.Screenshot;
import net.minecraft.client.renderer.LightTexture;
import net.minecraft.world.entity.item.ItemEntity;
import org.joml.Matrix3f;
import org.joml.Matrix4f;
import org.joml.Vector3f;
import org.lwjgl.opengl.GL11;
import org.lwjgl.opengl.GL30;
import ru.lavafrai.svogame.itemphysicguns.platform.ProbeTarget;

/** Measures the isolated drop in two orthographic views, including custom item renderers. */
public final class GroundProbe {
    public static final class NoSilhouette extends IllegalStateException {
        final boolean hasCompleteView;

        private NoSilhouette(boolean hasCompleteView) {
            super("Не удалось измерить полный силуэт предмета");
            this.hasCompleteView = hasCompleteView;
        }
    }

    private static final int SIZE = 384;
    private static final int BACKGROUND = 0x875519; // RGB bytes in NativeImage order
    private static RenderTarget activeTarget;
    private static GroundProbe measuring;
    private final ItemEntity drop;
    private final ItemTransform base;
    private final Matrix3f inverseView = new Matrix3f();
    private Matrix3f localAxes;

    private GroundProbe(ItemEntity source, ItemTransform base) {
        this.drop = source.copy();
        // ItemPhysic passes the entity ID as the model-override seed.
        drop.setId(source.getId());
        drop.setYRot(0);
        drop.setOnGround(true);
        drop.setOldPosAndRot();
        this.base = base;
    }

    public static RenderTarget currentTarget() {
        return RenderSystem.isOnRenderThread() ? activeTarget : null;
    }

    public static RenderTarget swapTarget(RenderTarget target) {
        RenderTarget previous = activeTarget;
        activeTarget = target;
        return previous;
    }

    /** Called at the same ItemPhysic injection point as normal adapter transforms. */
    public static boolean applyProbePose(ItemEntity entity, PoseStack pose) {
        if (measuring == null || measuring.drop != entity) return false;
        if (measuring.localAxes == null)
            measuring.localAxes = new Matrix3f(measuring.inverseView).mul(new Matrix3f(pose.last().pose()));
        measuring.base.applyTo(pose);
        return true;
    }

    public static Vector3f measure(ItemEntity entity, ItemTransform base) {
        RenderSystem.assertOnRenderThread();
        if (measuring != null) throw new IllegalStateException("Nested ground measurement");
        var probe = new GroundProbe(entity, base);
        measuring = probe;
        try {
            return probe.measure();
        } finally {
            measuring = null;
        }
    }

    private Vector3f measure() {
        var mc = Minecraft.getInstance();
        var buffers = mc.renderBuffers().bufferSource();
        buffers.endBatch();
        var projection = new Matrix4f(RenderSystem.getProjectionMatrix());
        var sorting = RenderSystem.getVertexSorting();
        var modelView = RenderSystem.getModelViewStack();
        int draw = GL11.glGetInteger(GL30.GL_DRAW_FRAMEBUFFER_BINDING);
        int read = GL11.glGetInteger(GL30.GL_READ_FRAMEBUFFER_BINDING);
        int[] viewport = new int[4];
        GL11.glGetIntegerv(GL11.GL_VIEWPORT, viewport);
        boolean depth = GL11.glIsEnabled(GL11.GL_DEPTH_TEST);
        boolean scissor = GL11.glIsEnabled(GL11.GL_SCISSOR_TEST);
        int[] box = new int[4];
        GL11.glGetIntegerv(GL11.GL_SCISSOR_BOX, box);
        var previous = activeTarget;
        TextureTarget target = null;
        modelView.pushPose();
        try {
            target = new TextureTarget(SIZE, SIZE, true, Minecraft.ON_OSX);
            ProbeTarget.enableStencil(target);
            activeTarget = target;
            RenderSystem.disableScissor();
            target.setClearColor(25/255f, 85/255f, 135/255f, 1);
            modelView.setIdentity();
            RenderSystem.applyModelViewMatrix();
            RenderSystem.enableDepthTest();
            RenderSystem.setProjectionMatrix(new Matrix4f().setOrtho(0, SIZE, SIZE, 0, -3000, 3000),
                VertexSorting.ORTHOGRAPHIC_Z);
            boolean hasCompleteView = false;
            for (float half = 1; half <= 16; half *= 2) {
                var front = silhouette(target, Axis.YP, 0, half);
                if (localAxes == null) throw new IllegalStateException("ItemPhysic не применил позу предмета");
                var side = silhouette(target, Axis.YP, 90, half);
                if (front == null || side == null) {
                    hasCompleteView |= front != null || side != null;
                    continue;
                }
                float unit = 2 * half / SIZE;
                float x = SIZE * .5f - front.center();
                float z = SIZE * .5f - side.center();
                float y = Math.max(front.bottom, side.bottom) + 1 - SIZE * .5f;
                var delta = new Vector3f(offset(x), offset(y), offset(z)).mul(unit);
                return localAxes.invert().transform(delta);
            }
            // A horizontal sprite can disappear in both side views even after its texture has loaded.
            throw new NoSilhouette(hasCompleteView || silhouette(target, Axis.XP, 90, 1) != null);
        } finally {
            try {
                buffers.endBatch();
            } finally {
                activeTarget = previous;
                if (target != null) target.destroyBuffers();
                modelView.popPose();
                RenderSystem.applyModelViewMatrix();
                RenderSystem.setProjectionMatrix(projection, sorting);
                GlStateManager._glBindFramebuffer(GL30.GL_DRAW_FRAMEBUFFER, draw);
                GlStateManager._glBindFramebuffer(GL30.GL_READ_FRAMEBUFFER, read);
                RenderSystem.viewport(viewport[0], viewport[1], viewport[2], viewport[3]);
                if (scissor) RenderSystem.enableScissor(box[0], box[1], box[2], box[3]);
                else RenderSystem.disableScissor();
                if (depth) RenderSystem.enableDepthTest(); else RenderSystem.disableDepthTest();
            }
        }
    }

    private record Bounds(int left, int right, int bottom) {
        float center() { return (left + right + 1) / 2f; }
    }

    // A one-pixel difference is within rasterization precision. Keep repeated placement stable.
    private static float offset(float pixels) { return Math.abs(pixels) <= 1 ? 0 : pixels; }

    private Bounds silhouette(TextureTarget target, Axis axis, float angle, float half) {
        var mc = Minecraft.getInstance();
        var buffers = mc.renderBuffers().bufferSource();
        target.clear(Minecraft.ON_OSX);
        target.bindWrite(true);
        GL11.glClear(GL11.GL_STENCIL_BUFFER_BIT);
        var pose = new PoseStack();
        // Keep model-view coordinates in front of the camera for renderers with their own face culling.
        pose.translate(SIZE * .5, SIZE * .5, -512);
        float scale = SIZE / (2 * half);
        pose.scale(scale, -scale, scale);
        pose.mulPose(axis.rotationDegrees(angle));
        inverseView.set(pose.last().pose()).invert();
        // The renderer draws just the model. The dispatcher would also draw its shadow.
        mc.getEntityRenderDispatcher().getRenderer(drop).render(drop, 0, 0, pose, buffers, LightTexture.FULL_BRIGHT);
        buffers.endBatch();
        int left = SIZE, right = -1, bottom = -1;
        try (var pixels = Screenshot.takeScreenshot(target)) {
            for (int y = 0; y < SIZE; y++) {
                for (int x = 0; x < SIZE; x++) {
                    if ((pixels.getPixelRGBA(x, y) & 0xffffff) == BACKGROUND) continue;
                    if (x == 0 || y == 0 || x == SIZE - 1 || y == SIZE - 1) return null;
                    left = Math.min(left, x);
                    right = Math.max(right, x);
                    bottom = y;
                }
            }
        }
        return right < left ? null : new Bounds(left, right, bottom);
    }
}
