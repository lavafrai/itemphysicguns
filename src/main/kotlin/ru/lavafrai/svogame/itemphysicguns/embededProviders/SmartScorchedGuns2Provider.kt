package ru.lavafrai.svogame.itemphysicguns.embededProviders

import net.minecraft.resources.ResourceLocation
import net.minecraft.world.entity.item.ItemEntity
import net.minecraftforge.registries.ForgeRegistries
import ru.lavafrai.svogame.itemphysicguns.ItemTransform
import ru.lavafrai.svogame.itemphysicguns.ItemTransformationProvider

class SmartScorchedGuns2Provider : ItemTransformationProvider {
    private val gunShelf = ResourceLocation("scguns", "gun_shelf")
    private val shelfPose = ItemTransform().translate(0f, 0f, -0.10f)
    private val modelPose = ItemTransform().translate(0f, 0f, -0.05f).rotateDegrees(y = 90f)
    private val poses = itemPoses("scguns",
        "bomb_lance" to ItemTransform().translate(0.19f, 0.29f, -0.065f),
        "crusader" to ItemTransform().translate(-0.19f, -0.29f, -0.25f).rotateDegrees(-75f, 132f),
        "niami" to ItemTransform().translate(0.37f, -0.13f, -0.315f).rotateDegrees(90f, -12f),
        "reflex_sight" to ItemTransform().translate(0.09f, 0.33f, -0.02f),
        "rat_king_and_queen" to ItemTransform().translate(0.23f, 0.05f, -0.30f).rotateDegrees(x = -90f),
        "whizzbanger" to ItemTransform().translate(-0.25f, 0.33f, -0.715f).rotateDegrees(40f, 90f),
    )

    override fun canApplyTransform(entity: ItemEntity): Boolean {
        val id = ForgeRegistries.ITEMS.getKey(entity.item.item) ?: return false
        return id.namespace == "scguns" && (id == gunShelf || id in poses || entity.has3dItemModel())
    }

    override fun getTransform(entity: ItemEntity, partialTicks: Float): ItemTransform {
        val id = ForgeRegistries.ITEMS.getKey(entity.item.item)
        if (id?.namespace != "scguns") return ItemTransform()
        if (id == gunShelf) return shelfPose.copy()
        val pose = poses[id]
        if (entity.has3dItemModel()) return pose?.followedBy(modelPose) ?: modelPose.copy()
        return pose?.copy() ?: ItemTransform()
    }
}
