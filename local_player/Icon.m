// Render the game's existing vector favicon at the macOS icon sizes, at build time.
#import <Cocoa/Cocoa.h>

int main(int argc, const char **argv) {
    @autoreleasepool {
        NSImage *image = [[NSImage alloc] initWithContentsOfFile:@(argv[1])];
        if (!image) return 1;
        for (int n = 16; n <= 512; n *= 2) {
            if (n == 64) continue;
            for (int scale = 1; scale <= 2; ++scale) {
                int size = n * scale;
                NSBitmapImageRep *rep = [[NSBitmapImageRep alloc] initWithBitmapDataPlanes:NULL
                    pixelsWide:size pixelsHigh:size bitsPerSample:8 samplesPerPixel:4 hasAlpha:YES
                    isPlanar:NO colorSpaceName:NSDeviceRGBColorSpace bytesPerRow:0 bitsPerPixel:0];
                [NSGraphicsContext saveGraphicsState];
                NSGraphicsContext.currentContext = [NSGraphicsContext graphicsContextWithBitmapImageRep:rep];
                [image drawInRect:NSInsetRect(NSMakeRect(0, 0, size, size), size * 0.085, size * 0.085)];
                [NSGraphicsContext restoreGraphicsState];
                NSString *file = [NSString stringWithFormat:@"%@/icon_%dx%d%@.png", @(argv[2]), n, n,
                                  scale == 2 ? @"@2x" : @""];
                if (![[rep representationUsingType:NSBitmapImageFileTypePNG properties:@{}]
                      writeToFile:file atomically:YES]) return 2;
            }
        }
    }
    return 0;
}
