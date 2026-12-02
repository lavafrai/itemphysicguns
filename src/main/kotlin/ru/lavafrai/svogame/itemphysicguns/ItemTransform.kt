package ru.lavafrai.svogame.itemphysicguns

import com.mojang.blaze3d.vertex.PoseStack
import com.mojang.math.Axis
import net.minecraft.world.entity.item.ItemEntity
import org.joml.Quaternionf
import org.joml.Vector3f


class ItemTransform(
    val translation: Vector3f = Vector3f(0f, 0f, 0f),
    val rotation: Quaternionf = Quaternionf(),
    val scale: Vector3f = Vector3f(1f, 1f, 1f)
) {
    private var appendedSteps: List<ItemTransform> = emptyList()

    fun applyTo(poseStack: PoseStack) {
        applyStep(poseStack)
        for (step in appendedSteps) step.applyStep(poseStack)
    }

    private fun applyStep(poseStack: PoseStack) {
        poseStack.translate(translation.x, translation.y, translation.z)
        poseStack.mulPose(rotation)

        if (scale.x != 1f || scale.y != 1f || scale.z != 1f) {
            poseStack.scale(scale.x, scale.y, scale.z)
        }
    }

    fun translate(x: Float = 0f, y: Float = 0f, z: Float = 0f) = apply {
        translation.add(x, y, z)
    }

    fun rotateDegrees(x: Float = 0f, y: Float = 0f, z: Float = 0f) = apply {
        if (x != 0f) rotation.mul(Axis.XP.rotationDegrees(x))
        if (y != 0f) rotation.mul(Axis.YP.rotationDegrees(y))
        if (z != 0f) rotation.mul(Axis.ZP.rotationDegrees(z))
    }

    fun rotate(quaternion: Quaternionf) = apply {
        rotation.mul(quaternion)
    }

    fun scale(x: Float = 1f, y: Float = 1f, z: Float = 1f) = apply {
        scale.mul(x, y, z)
    }

    fun scale(uniform: Float) = scale(uniform, uniform, uniform)

    /** Opt this drop into silhouette-based placement after choosing its rotation and scale. */
    fun autoPlace(entity: ItemEntity): ItemTransform = AutoPlacement.resolve(entity, this)

    /** Applies [other] after this transform, in the same order as two calls to [applyTo]. */
    operator fun plusAssign(other: ItemTransform) {
        val firstStep = ItemTransform(Vector3f(other.translation), Quaternionf(other.rotation), Vector3f(other.scale))
        appendedSteps = appendedSteps + firstStep + other.appendedSteps
    }

    internal fun followedBy(other: ItemTransform) = copy().apply { this += other }

    fun copy(
        translation: Vector3f = this.translation,
        rotation: Quaternionf = this.rotation,
        scale: Vector3f = this.scale
    ) = ItemTransform(translation, rotation, scale).also { it.appendedSteps = appendedSteps }

    operator fun component1() = translation
    operator fun component2() = rotation
    operator fun component3() = scale

    override fun equals(other: Any?) = other is ItemTransform &&
        translation == other.translation && rotation == other.rotation && scale == other.scale &&
        appendedSteps == other.appendedSteps

    override fun hashCode(): Int {
        val stepHash = (translation.hashCode() * 31 + rotation.hashCode()) * 31 + scale.hashCode()
        return if (appendedSteps.isEmpty()) stepHash else stepHash * 31 + appendedSteps.hashCode()
    }

    override fun toString(): String {
        val step = "ItemTransform(translation=$translation, rotation=$rotation, scale=$scale)"
        return if (appendedSteps.isEmpty()) step else "$step + $appendedSteps"
    }
}

fun PoseStack.applyTransform(transform: ItemTransform) {
    transform.applyTo(this)
}
