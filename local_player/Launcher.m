// macOS launcher. All gameplay and process ownership beyond this pipe stay in Python.
#import <Cocoa/Cocoa.h>
#import <signal.h>

static volatile sig_atomic_t interrupted = 0;
static void interrupt(int sig) { interrupted = 1; }

@interface Player : NSObject <NSApplicationDelegate, NSWindowDelegate>
@property NSTask *game;
@property NSPipe *lifetime;
@property NSURL *profile, *reply, *url;
@property NSWindow *window;
@property NSTextField *status;
@property NSButton *play;
@property NSTimer *timer;
@property NSTimeInterval started, quitting;
@property BOOL testing, windowTest, joined, finished;
@property int result;
@end

@implementation Player

- (void)openGame:(id)sender {
    if (!self.url || self.testing || self.windowTest) return;
    if (![NSWorkspace.sharedWorkspace openURL:self.url]) {
        self.status.stringValue = @"Open the address below in your browser.";
        [self.window makeKeyAndOrderFront:nil];
    }
}

- (void)stop {
    if (self.quitting) return;
    self.quitting = NSProcessInfo.processInfo.systemUptime;
    self.play.enabled = NO;
    self.status.stringValue = @"Saving and closing…";
    [self.lifetime.fileHandleForWriting closeFile];
}

- (void)complete:(NSString *)error {
    if (self.finished) return;
    self.finished = YES;
    [self.timer invalidate];
    if (self.reply) [NSFileManager.defaultManager removeItemAtURL:self.reply error:nil];
    if (error) {
        self.result = 1;
        NSString *message = [NSString stringWithFormat:@"%@\n\nCheck the launch log in %@", error, self.profile.path];
        fprintf(stderr, "%s\n", message.UTF8String);
        if (!self.testing) {
            NSAlert *alert = [NSAlert new];
            alert.messageText = @"Apex RC couldn’t start or stopped unexpectedly.";
            alert.informativeText = message;
            [alert runModal];
        }
    }
    if (!self.testing) {
        if (self.quitting) [NSApp replyToApplicationShouldTerminate:YES];
        else [NSApp terminate:nil];
    }
}

- (void)poll:(NSTimer *)timer {
    NSTimeInterval now = NSProcessInfo.processInfo.systemUptime;
    if (interrupted && !self.quitting) {
        interrupted = 0;
        if (self.testing) [self stop];
        else {
            // AppKit can enter a nested termination loop. Leave this timer
            // callback before asking it to quit so it can observe child exit.
            [NSApp performSelector:@selector(terminate:) withObject:nil afterDelay:0];
            return;
        }
    }
    BOOL running = self.game.running;
    if (!self.url && !self.quitting) {
        NSData *data = [NSData dataWithContentsOfURL:self.reply];
        if (data) {
            NSDictionary *reply = [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
            NSInteger port = [reply[@"port"] integerValue];
            if (port >= 1024 && port <= 65535) {
                self.url = [NSURL URLWithString:[NSString stringWithFormat:@"http://127.0.0.1:%ld", (long)port]];
                self.joined = [reply[@"joined"] boolValue];
                [NSFileManager.defaultManager removeItemAtURL:self.reply error:nil];
                self.status.stringValue = self.url.absoluteString;
                self.play.enabled = YES;
                printf("%s: %s\n", self.joined ? "Already running" : "Ready", self.url.absoluteString.UTF8String);
                fflush(stdout);
                [self openGame:nil];
            }
        }
    }
    if (!running) {
        BOOL clean = self.joined || (self.quitting && self.game.terminationStatus == 0);
        [self complete:clean ? nil : @"The local game service exited."];
    } else if (self.quitting && now - self.quitting > 15) {
        [self.game terminate];
    } else if (!self.url && !self.quitting && now - self.started > 110) {
        fprintf(stderr, "Startup timed out\n");
        [self.game terminate];
    }
}

- (void)start {
    NSError *error = nil;
    NSFileManager *files = NSFileManager.defaultManager;
    if (![files createDirectoryAtURL:self.profile withIntermediateDirectories:YES
                           attributes:@{NSFilePosixPermissions: @0700} error:&error]) {
        [self complete:error.localizedDescription];
        return;
    }
    NSURL *root = [NSBundle.mainBundle.resourceURL URLByAppendingPathComponent:@"player" isDirectory:YES];
    self.reply = [self.profile URLByAppendingPathComponent:NSUUID.UUID.UUIDString];
    NSURL *log = [self.profile URLByAppendingPathComponent:@"Launch.log"];
    if (![files fileExistsAtPath:log.path]) [files createFileAtPath:log.path contents:nil attributes:nil];
    NSFileHandle *output = [NSFileHandle fileHandleForWritingToURL:log error:&error];
    if (!output) {
        [self complete:error.localizedDescription];
        return;
    }
    if ([output seekToEndOfFile] > 1024 * 1024) [output truncateFileAtOffset:0];
    self.lifetime = [NSPipe pipe];
    self.game = [NSTask new];
    self.game.executableURL = [root URLByAppendingPathComponent:@"bin/python3.11"];
    self.game.currentDirectoryURL = self.profile;
    self.game.arguments = @[@"-IB", [root URLByAppendingPathComponent:@"entry.py"].path, self.reply.path];
    self.game.environment = @{
        @"HOME": (self.testing || self.windowTest) ? self.profile.path : NSHomeDirectory(),
        @"LANG": @"en_US.UTF-8", @"TMPDIR": NSTemporaryDirectory(), @"PATH": @"/no-tools",
        @"CAR_GAME_HOME": self.profile.path,
        @"NUMBA_THREADING_LAYER": @"workqueue",
        @"NUMBA_CACHE_DIR": [self.profile URLByAppendingPathComponent:@"JIT"].path
    };
    self.game.standardInput = self.lifetime;
    self.game.standardOutput = output;
    self.game.standardError = output;
    self.started = NSProcessInfo.processInfo.systemUptime;
    if (![self.game launchAndReturnError:&error]) {
        [self complete:error.localizedDescription];
        return;
    }
    [output closeFile];
    self.timer = [NSTimer scheduledTimerWithTimeInterval:0.05 target:self selector:@selector(poll:)
                                              userInfo:nil repeats:YES];
    [NSRunLoop.mainRunLoop addTimer:self.timer forMode:NSModalPanelRunLoopMode];
}

- (void)applicationDidFinishLaunching:(NSNotification *)note {
    NSMenu *menu = [NSMenu new];
    NSMenu *appMenu = [NSMenu new];
    [appMenu addItemWithTitle:@"Quit Apex RC" action:@selector(terminate:) keyEquivalent:@"q"];
    [menu addItemWithTitle:@"" action:nil keyEquivalent:@""].submenu = appMenu;
    NSApp.mainMenu = menu;
    self.window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0, 0, 388, 192)
        styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskMiniaturizable
        backing:NSBackingStoreBuffered defer:NO];
    self.window.title = @"Apex RC";
    self.window.releasedWhenClosed = NO;
    self.window.delegate = self;
    NSImageView *icon = [NSImageView imageViewWithImage:NSApp.applicationIconImage];
    icon.frame = NSMakeRect(24, 110, 58, 58);
    NSTextField *title = [NSTextField labelWithString:@"Apex RC"];
    title.font = [NSFont boldSystemFontOfSize:22];
    title.frame = NSMakeRect(95, 139, 240, 29);
    self.status = [NSTextField labelWithString:@"Starting the local game…"];
    self.status.selectable = YES;
    self.status.frame = NSMakeRect(95, 110, 272, 24);
    NSTextField *hint = [NSTextField labelWithString:@"Keep this window open while you play."];
    hint.frame = NSMakeRect(26, 72, 340, 24);
    self.play = [NSButton buttonWithTitle:@"Open in Browser" target:self action:@selector(openGame:)];
    self.play.frame = NSMakeRect(208, 22, 158, 34);
    self.play.enabled = NO;
    NSButton *quit = [NSButton buttonWithTitle:@"Quit Game" target:NSApp action:@selector(terminate:)];
    quit.frame = NSMakeRect(20, 22, 124, 34);
    for (NSView *view in @[icon, title, self.status, hint, self.play, quit]) [self.window.contentView addSubview:view];
    [self.window center];
    [self.window makeKeyAndOrderFront:nil];
    [self start];
}

- (BOOL)applicationShouldHandleReopen:(NSApplication *)sender hasVisibleWindows:(BOOL)visible {
    [self.window makeKeyAndOrderFront:nil];
    [self openGame:nil];
    return YES;
}

- (BOOL)windowShouldClose:(NSWindow *)sender {
    [NSApp terminate:nil];
    return NO;
}

- (NSApplicationTerminateReply)applicationShouldTerminate:(NSApplication *)sender {
    if (self.finished || !self.game.running) return NSTerminateNow;
    [self stop];
    return NSTerminateLater;
}
@end

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        signal(SIGTERM, interrupt);
        signal(SIGINT, interrupt);
        Player *player = [Player new];
        if (argc == 4 && !strcmp(argv[1], "--no-browser") && !strcmp(argv[2], "--profile")) {
            player.testing = YES;
            player.profile = [NSURL fileURLWithPath:[NSString stringWithUTF8String:argv[3]] isDirectory:YES];
            [player start];
            while (!player.finished) {
                @autoreleasepool {
                    [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.02]];
                }
            }
            return player.result;
        }
        if (argc == 4 && !strcmp(argv[1], "--window-test") && !strcmp(argv[2], "--profile")) {
            player.windowTest = YES;
            player.profile = [NSURL fileURLWithPath:[NSString stringWithUTF8String:argv[3]] isDirectory:YES];
        } else {
            NSURL *support = [NSFileManager.defaultManager URLsForDirectory:NSApplicationSupportDirectory
                                                                 inDomains:NSUserDomainMask].firstObject;
            player.profile = [support URLByAppendingPathComponent:@"Apex RC" isDirectory:YES];
        }
        NSApplication *app = [NSApplication sharedApplication];
        app.delegate = player;
        [app setActivationPolicy:NSApplicationActivationPolicyRegular];
        [app run];
        return player.result;
    }
}
