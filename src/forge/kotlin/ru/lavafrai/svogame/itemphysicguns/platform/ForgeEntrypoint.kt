package ru.lavafrai.svogame.itemphysicguns.platform

import com.mojang.logging.LogUtils
import net.minecraftforge.api.distmarker.Dist
import net.minecraftforge.fml.ModList
import net.minecraftforge.fml.common.Mod
import net.minecraftforge.fml.event.lifecycle.FMLCommonSetupEvent
import net.minecraftforge.fml.loading.FMLEnvironment
import ru.lavafrai.svogame.itemphysicguns.ItemPhysicGuns
import thedarkcolour.kotlinforforge.forge.MOD_BUS

@Mod(ItemPhysicGuns.MODID)
class ForgeEntrypoint {
    init {
        ItemPhysicGuns.initialize(ModList.get()::isLoaded)
        if (FMLEnvironment.dist == Dist.CLIENT) ForgeClientEvents.register(MOD_BUS)
        MOD_BUS.addListener(this::commonSetup)
    }

    private fun commonSetup(@Suppress("UNUSED_PARAMETER") event: FMLCommonSetupEvent) {
        LogUtils.getLogger().info("ItemPhysicGuns mod started.")
    }
}
