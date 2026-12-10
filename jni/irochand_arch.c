/*
 * irochand_arch.c — کتابخانه بومی کوچک Irochand
 * این فایل در CI با ابزارهای NDK (clang) برای هر دو معماری به‌صورت
 * جداگانه کامپایل می‌شود تا APK هر نسخه واقعاً مختص معماری خودش باشد:
 *   - نسخه arm32: lib/armeabi-v7a/libirochand_arch.so
 *   - نسخه arm64: lib/arm64-v8a/libirochand_arch.so
 */

int irochand_native_arch_bits(void) {
#if defined(__aarch64__)
    return 64;
#else
    return 32;
#endif
}

const char *irochand_native_arch_name(void) {
#if defined(__aarch64__)
    return "arm64-v8a";
#else
    return "armeabi-v7a";
#endif
}
