package ru.lavafrai.svogame.itemphysicguns.embededProviders

import net.minecraft.core.registries.BuiltInRegistries
import net.minecraft.core.registries.Registries
import net.minecraft.resources.ResourceLocation
import net.minecraft.tags.TagKey
import net.minecraft.world.entity.item.ItemEntity
import net.minecraft.world.item.Item
import net.minecraft.world.item.ItemStack
import ru.lavafrai.svogame.itemphysicguns.ItemTransform
import ru.lavafrai.svogame.itemphysicguns.ItemTransformationProvider

class SuperbWarfareProvider : ItemTransformationProvider {
    private val guns = TagKey.create<Item>(Registries.ITEM, ResourceLocation("superbwarfare", "gun"))
    private val gunPose = ItemTransform().translate(0f, 0f, -0.05f).rotateDegrees(y = 90f)
    private val poses = itemPoses("superbwarfare",
        "aurelia_sceptre" to ItemTransform().translate(-0.02f, -0.96f, -0.42f).rotateDegrees(30f, 63f).followedBy(gunPose),
        "javelin" to ItemTransform().translate(0.05f, 0.18f, -0.125f).rotateDegrees(x = -90f, z = 3f).followedBy(gunPose),
        "knife" to ItemTransform().translate(-0.03f, 0.18f, -0.035f).rotateDegrees(y = 90f),
        "t_baton" to ItemTransform().translate(0.05f, 0.05f, 0.165f).rotateDegrees(x = 90f),
        "steel_pipe" to ItemTransform().translate(0f, 0.15f, -0.245f).rotateDegrees(x = -90f),
        "tm_62" to ItemTransform().rotateDegrees(x = -90f),
        "taser_electrode" to ItemTransform().translate(0f, 0.17f, 0.07f),
        "handgun_ammo_box" to ItemTransform().translate(0f, 0.10f, -0.33f).rotateDegrees(x = -90f),
    )
    private val electricBaton = ResourceLocation("superbwarfare", "electric_baton")
    private val openBatonPose = ItemTransform().translate(0.03f, 0.25f, 0.045f)

    private fun poseFor(stack: ItemStack): ItemTransform? {
        val id = BuiltInRegistries.ITEM.getKey(stack.item)
        if (id == electricBaton && stack.tag?.getBoolean("Open") == true) return openBatonPose
        return poses[id]
    }

    override fun canApplyTransform(entity: ItemEntity) =
        poseFor(entity.item) != null || (entity.item.`is`(guns) && entity.has3dItemModel())

    override fun getTransform(entity: ItemEntity, partialTicks: Float) =
        (poseFor(entity.item) ?: gunPose).copy().autoPlace(entity)
}
