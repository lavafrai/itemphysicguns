package ru.lavafrai.svogame.itemphysicguns.platform;

import com.mojang.blaze3d.pipeline.TextureTarget;
import com.mojang.blaze3d.platform.GlStateManager;
import org.lwjgl.opengl.GL11;
import org.lwjgl.opengl.GL30;

public final class ProbeTarget {
    private ProbeTarget() {}

    public static void enableStencil(TextureTarget target) {
        // Use the existing depth texture so RenderTarget still owns its lifetime.
        int previousTexture = GL11.glGetInteger(GL11.GL_TEXTURE_BINDING_2D);
        int depthTexture = target.getDepthTextureId();
        target.bindWrite(false);
        try {
            GlStateManager._bindTexture(depthTexture);
            GL11.glTexImage2D(GL11.GL_TEXTURE_2D, 0, GL30.GL_DEPTH24_STENCIL8,
                    target.width, target.height, 0, GL30.GL_DEPTH_STENCIL, GL30.GL_UNSIGNED_INT_24_8, 0L);
            GL30.glFramebufferTexture2D(GL30.GL_FRAMEBUFFER, GL30.GL_STENCIL_ATTACHMENT,
                    GL11.GL_TEXTURE_2D, depthTexture, 0);
            if (GL30.glCheckFramebufferStatus(GL30.GL_FRAMEBUFFER) != GL30.GL_FRAMEBUFFER_COMPLETE) {
                throw new IllegalStateException("Incomplete stencil framebuffer");
            }
        } finally {
            GlStateManager._bindTexture(previousTexture);
        }
    }
}
