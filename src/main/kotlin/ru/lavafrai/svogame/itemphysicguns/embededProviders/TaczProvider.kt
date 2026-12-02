package ru.lavafrai.svogame.itemphysicguns.embededProviders

import com.tacz.guns.api.item.IAmmo
import com.tacz.guns.api.item.IAttachment
import com.tacz.guns.api.item.IGun
import net.minecraft.core.registries.BuiltInRegistries
import net.minecraft.resources.ResourceLocation
import net.minecraft.world.entity.item.ItemEntity
import net.minecraft.world.item.ItemStack
import ru.lavafrai.svogame.itemphysicguns.ItemTransform
import ru.lavafrai.svogame.itemphysicguns.ItemTransformationProvider

class TaczProvider : ItemTransformationProvider {
    private val ammo = ResourceLocation("tacz", "ammo")
    private val gun = ResourceLocation("tacz", "modern_kinetic_gun")
    private val m870 = ResourceLocation("tacz", "m870")
    private val rpgRocket = ResourceLocation("tacz", "rpg_rocket")
    private val gunPose = ItemTransform().translate(0f, 0f, -0.03f).rotateDegrees(y = 90f)
    private val m870Pose = ItemTransform().translate(0.05f, -0.21f, -0.01f).followedBy(gunPose)
    private val rocketPose = ItemTransform().translate(0f, 0.14f, -0.295f).rotateDegrees(x = -93f)
    private val attachmentPose = ItemTransform().translate(0f, 0f, -0.03f).rotateDegrees(y = -90f).scale(1.2f)

    private fun isRpgRocket(stack: ItemStack): Boolean {
        val item = stack.item
        return item is IAmmo && stack.tag != null && BuiltInRegistries.ITEM.getKey(item) == ammo &&
            item.getAmmoId(stack) == rpgRocket
    }

    override fun canApplyTransform(entity: ItemEntity): Boolean {
        val stack = entity.item
        return stack.item is IGun || stack.item is IAttachment || isRpgRocket(stack)
    }

    override fun getTransform(entity: ItemEntity, partialTicks: Float): ItemTransform {
        val stack = entity.item
        val pose = when (val item = stack.item) {
            is IGun -> {
                val isM870 = stack.tag != null && BuiltInRegistries.ITEM.getKey(item) == gun && item.getGunId(stack) == m870
                if (isM870) m870Pose.copy() else gunPose.copy()
            }
            is IAttachment -> {
                val id = stack.tag?.let { item.getAttachmentId(stack).toString() }
                if (id == null || "oem" in id || "extended_mag" in id) ItemTransform() else attachmentPose.copy()
            }
            else -> if (isRpgRocket(stack)) rocketPose.copy() else ItemTransform()
        }
        return pose.autoPlace(entity)
    }
}
