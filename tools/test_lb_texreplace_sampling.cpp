#include "../port/runner/src/lb_texreplace_sampling.h"
#include <cassert>

int main() {
    // Twofold replacement of an 8x8 DS texture, with a distinct red value and
    // alpha for each output x coordinate. This tests sub-texel addressing,
    // clamping, repeat and mirrored repeat on both sides of the texture.
    unsigned char pixels[16 * 16 * 4] = {};
    for (int y = 0; y < 16; ++y) for (int x = 0; x < 16; ++x) {
        unsigned char* p = pixels + (y * 16 + x) * 4;
        p[0] = (unsigned char)(x * 2); p[1] = (unsigned char)(y * 2); p[3] = 23;
    }
    auto check = [&](uint32_t param, int16_t s, int16_t t, int x, int y) {
        uint16_t color = 0; uint8_t alpha = 0;
        lb_texreplace_sample_pixels(pixels, 16, 16, 8, param, s, t, &color, &alpha);
        assert((color & 31) == x && ((color >> 5) & 31) == y && alpha == 23);
    };
    check(0, 8, 8, 1, 1);                    // half an original texel
    check(0, -8, 200, 0, 15);                // clamped edges
    check((1u << 16) | (1u << 17), -1, 128, 15, 0); // repeat
    check((1u << 16) | (1u << 18), -1, 0, 0, 0);    // mirrored repeat
    check((1u << 16) | (1u << 18), 128, 0, 15, 0);
}
