package ru.lavafrai.svogame.itemphysicguns.portable;

import java.io.IOException;
import java.lang.invoke.MethodType;
import java.lang.reflect.AccessibleObject;
import java.lang.reflect.Constructor;
import java.lang.reflect.Field;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.util.Map;
import java.util.Properties;
import java.util.concurrent.ConcurrentHashMap;

final class GameAccess {
    private static final Properties BINDINGS = new Properties();
    private static final Map<String, AccessibleObject> MEMBERS = new ConcurrentHashMap<>();
    private static final ClassLoader LOADER = GameAccess.class.getClassLoader();

    static {
        try (var source = GameAccess.class.getResourceAsStream("/ipg-game.properties")) {
            BINDINGS.load(source);
        } catch (IOException error) {
            throw new ExceptionInInitializerError(error);
        }
    }

    static String binding(String key) {
        return BINDINGS.getProperty(key);
    }

    static String[] member(String key) {
        return binding(key).split("\\|");
    }

    static boolean has(String key) {
        return BINDINGS.containsKey(key);
    }

    static Class<?> type(String key) {
        return classFor(binding(key));
    }

    private static Class<?> classFor(String name) {
        try {
            return Class.forName(name, false, LOADER);
        } catch (ClassNotFoundException error) {
            throw new IllegalStateException("Minecraft class " + name, error);
        }
    }

    private static AccessibleObject resolve(String key) {
        var binding = member(key);
        try {
            Class<?> type = classFor(binding[0]);
            AccessibleObject member;
            if (binding.length == 2) {
                member = type.getDeclaredField(binding[1]);
            } else {
                var parameters = MethodType.fromMethodDescriptorString(binding[2], LOADER).parameterArray();
                if (binding[1].equals("<init>")) member = type.getDeclaredConstructor(parameters);
                else member = type.getDeclaredMethod(binding[1], parameters);
            }
            member.setAccessible(true);
            return member;
        } catch (ReflectiveOperationException error) {
            throw new IllegalStateException("Minecraft binding " + key, error);
        }
    }

    static int parameterCount(String key) {
        return MethodType.fromMethodDescriptorString(member(key)[2], LOADER).parameterCount();
    }

    static Object get(String key, Object receiver) {
        try {
            return ((Field) MEMBERS.computeIfAbsent(key, GameAccess::resolve)).get(receiver);
        } catch (IllegalAccessException error) {
            throw new IllegalStateException(key, error);
        }
    }

    static void set(String key, Object receiver, Object value) {
        try {
            ((Field) MEMBERS.computeIfAbsent(key, GameAccess::resolve)).set(receiver, value);
        } catch (IllegalAccessException error) {
            throw new IllegalStateException(key, error);
        }
    }

    static Object call(String key, Object receiver, Object... arguments) {
        try {
            var member = MEMBERS.computeIfAbsent(key, GameAccess::resolve);
            if (member instanceof Constructor<?> constructor) return constructor.newInstance(arguments);
            return ((Method) member).invoke(receiver, arguments);
        } catch (InvocationTargetException error) {
            if (error.getCause() instanceof RuntimeException runtime) throw runtime;
            if (error.getCause() instanceof Error failure) throw failure;
            throw new IllegalStateException(key, error.getCause());
        } catch (ReflectiveOperationException | IllegalArgumentException error) {
            throw new IllegalStateException("Minecraft binding " + key, error);
        }
    }
}
