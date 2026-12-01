package ru.lavafrai.svogame.itemphysicguns.worker;

import com.google.gson.JsonObject;
import com.mojang.blaze3d.pipeline.TextureTarget;
import com.mojang.blaze3d.platform.Lighting;
import com.mojang.blaze3d.systems.RenderSystem;
import com.mojang.blaze3d.vertex.PoseStack;
import com.mojang.blaze3d.vertex.VertexSorting;
import com.mojang.math.Axis;
import net.minecraft.client.*;
import net.minecraft.client.renderer.LightTexture;
import net.minecraft.client.renderer.texture.OverlayTexture;
import net.minecraft.world.entity.item.ItemEntity;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.levelgen.Heightmap;
import net.minecraft.world.phys.Vec3;
import net.minecraftforge.client.model.data.ModelData;
import org.joml.Matrix4f;
import org.lwjgl.opengl.GL11;
import org.lwjgl.opengl.GL12;
import ru.lavafrai.svogame.itemphysicguns.pose.PoseTable;
import java.io.IOException;
import java.nio.ByteBuffer;

public final class Stage {
    private static TextureTarget activeTarget;
    private TextureTarget target;
    private ByteBuffer readback;

    public static TextureTarget currentTarget() {
        return RenderSystem.isOnRenderThread() ? activeTarget : null;
    }

    byte[] render(Minecraft mc, ItemStack stack, JsonObject request, boolean preview) throws IOException {
        int w = request.get("width").getAsInt(), h = request.get("height").getAsInt();
        if (w < 64 || h < 64 || w > 2048 || h > 2048) throw new IllegalArgumentException("Expected 64–2048 pixels per side");
        // The studio uses daylight for the block, item and vanilla shadow alike.
        mc.level.setDayTime(6000L);
        mc.level.setRainLevel(0);
        mc.level.setThunderLevel(0);
        mc.level.updateSkyBrightness();
        int x = mc.player.getBlockX(), z = mc.player.getBlockZ();
        int y = mc.level.getHeight(Heightmap.Types.MOTION_BLOCKING, x, z);
        var entity = new ItemEntity(mc.level,x+.5,y,z+.5,stack.copy());
        entity.setNoGravity(true);
        entity.setDeltaMovement(Vec3.ZERO);
        entity.tick();
        ((PreviewDrop)entity).itemstudio$setPose(PoseTable.decode(request.getAsJsonObject("pose")));
        entity.setPos(x+.5,y,z+.5);
        entity.setOnGround(true);
        entity.setXRot(0);
        entity.setYRot(0);
        // This detached entity does not receive the level tick that initializes interpolation.
        entity.setOldPosAndRot();
        if (target == null) {
            target = new TextureTarget(w, h, true, Minecraft.ON_OSX);
            // Forge reallocates a framebuffer the first time a mod requests a stencil.
            target.enableStencil();
        } else if (target.width != w || target.height != h) {
            target.resize(w, h, Minecraft.ON_OSX);
        }
        var modelView = RenderSystem.getModelViewStack();
        var buffers = mc.renderBuffers().bufferSource();
        buffers.endBatch();
        RenderSystem.backupProjectionMatrix();
        modelView.pushPose();
        try {
            activeTarget = target;
            target.setClearColor(.13f,.17f,.21f,1);
            target.clear(Minecraft.ON_OSX);
            target.bindWrite(true);
            GL11.glClear(GL11.GL_STENCIL_BUFFER_BIT);
            RenderSystem.setProjectionMatrix(new Matrix4f().setOrtho(0,w,h,0,-3000,3000),VertexSorting.ORTHOGRAPHIC_Z);
            modelView.setIdentity();
            RenderSystem.applyModelViewMatrix();
            RenderSystem.enableDepthTest();
            Lighting.setupForEntityInInventory();
            PoseStack p = new PoseStack();
            float size = Math.min(w,h)*.54f*request.get("zoom").getAsFloat();
            // Keep the stage in front of the camera so vanilla's shadow depth bias
            // consistently brings its decal towards the camera across the block face.
            p.translate(w*.5,h*.49,-512);
            p.scale(size,-size,size);
            p.mulPose(Axis.XP.rotationDegrees(request.get("elevation").getAsFloat()));
            p.mulPose(Axis.YP.rotationDegrees(request.get("yaw").getAsFloat()));
            p.pushPose();
            p.translate(-.5,-1,-.5);
            mc.getBlockRenderer().renderSingleBlock(Blocks.SMOOTH_STONE.defaultBlockState(), p, buffers,
                LightTexture.FULL_BRIGHT, OverlayTexture.NO_OVERLAY, ModelData.EMPTY, null);
            p.popPose();
            // In game the terrain depth is already present when entity shadows blend onto it.
            buffers.endBatch();
            // The camera orbits this entity origin. The dispatcher projects its shadow
            // there in world space, independently of the model's editable transform.
            mc.getEntityRenderDispatcher().render(entity,0,0,0,0,0,p,buffers,LightTexture.FULL_BRIGHT);
            buffers.endBatch();
            if (preview) return readPreview(w,h);
            try (var pixels = Screenshot.takeScreenshot(target)) { return pixels.asByteArray(); }
        } finally {
            try { buffers.endBatch(); } finally {
                activeTarget = null;
                modelView.popPose();
                RenderSystem.applyModelViewMatrix();
                RenderSystem.restoreProjectionMatrix();
                mc.getMainRenderTarget().bindWrite(true);
                Lighting.setupFor3DItems();
            }
        }
    }

    // The local viewport consumes bottom-up BGRA directly. File exports still use Minecraft's PNG writer.
    private byte[] readPreview(int width, int height) {
        int size = width * height * 4;
        if (readback == null || readback.capacity() < size) readback = ByteBuffer.allocateDirect(size);
        readback.clear().limit(size);
        target.bindWrite(false);
        int rowLength = GL11.glGetInteger(GL11.GL_PACK_ROW_LENGTH);
        int skipRows = GL11.glGetInteger(GL11.GL_PACK_SKIP_ROWS);
        int skipPixels = GL11.glGetInteger(GL11.GL_PACK_SKIP_PIXELS);
        int alignment = GL11.glGetInteger(GL11.GL_PACK_ALIGNMENT);
        try {
            GL11.glPixelStorei(GL11.GL_PACK_ROW_LENGTH,0);
            GL11.glPixelStorei(GL11.GL_PACK_SKIP_ROWS,0);
            GL11.glPixelStorei(GL11.GL_PACK_SKIP_PIXELS,0);
            GL11.glPixelStorei(GL11.GL_PACK_ALIGNMENT,4);
            GL11.glReadPixels(0,0,width,height,GL12.GL_BGRA,GL11.GL_UNSIGNED_BYTE,readback);
        } finally {
            GL11.glPixelStorei(GL11.GL_PACK_ROW_LENGTH,rowLength);
            GL11.glPixelStorei(GL11.GL_PACK_SKIP_ROWS,skipRows);
            GL11.glPixelStorei(GL11.GL_PACK_SKIP_PIXELS,skipPixels);
            GL11.glPixelStorei(GL11.GL_PACK_ALIGNMENT,alignment);
        }
        byte[] frame = new byte[size];
        readback.get(frame);
        return frame;
    }

    void close() {
        if (target != null) target.destroyBuffers();
        target = null;
        readback = null;
    }
}
