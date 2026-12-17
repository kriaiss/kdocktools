#include <ApplicationServices/ApplicationServices.h>
#include <CoreGraphics/CoreGraphics.h>
#include <stdatomic.h>
#include <stdbool.h>

static _Atomic(uint32_t) g_locked_display_id = 0;
static CFMachPortRef g_tap = NULL;
static CFRunLoopSourceRef g_source = NULL;

typedef struct {
    uint32_t id;
    CGRect bounds;
} DisplayEntry;

static DisplayEntry g_displays[16];
static int g_display_count = 0;

static bool is_outer_bottom_edge(CGPoint pt, int current_idx) {
    CGFloat bottom = g_displays[current_idx].bounds.origin.y + g_displays[current_idx].bounds.size.height;
    if (pt.y < bottom - 4.0) {
        return false;
    }
    CGPoint below_pt = CGPointMake(pt.x, bottom + 5.0);
    for (int j = 0; j < g_display_count; j++) {
        if (j != current_idx && CGRectContainsPoint(g_displays[j].bounds, below_pt)) {
            return false;
        }
    }
    return true;
}

static CGEventRef event_callback(CGEventTapProxy proxy, CGEventType type, CGEventRef event, void *refcon) {
    if (type == kCGEventTapDisabledByTimeout || type == kCGEventTapDisabledByUserInput) {
        if (g_tap) {
            CGEventTapEnable(g_tap, true);
        }
        return event;
    }

    uint32_t locked_id = atomic_load(&g_locked_display_id);
    if (locked_id == 0 || g_display_count == 0) {
        return event;
    }

    CGPoint pt = CGEventGetLocation(event);
    for (int i = 0; i < g_display_count; i++) {
        if (CGRectContainsPoint(g_displays[i].bounds, pt)) {
            if (g_displays[i].id != locked_id) {
                if (is_outer_bottom_edge(pt, i)) {
                    return NULL;
                }
            }
            break;
        }
    }
    return event;
}

void docklock_set_displays(const uint32_t *ids, const double *bounds_xywh, int count) {
    g_display_count = count > 16 ? 16 : count;
    for (int i = 0; i < g_display_count; i++) {
        g_displays[i].id = ids[i];
        g_displays[i].bounds = CGRectMake(
            bounds_xywh[i * 4],
            bounds_xywh[i * 4 + 1],
            bounds_xywh[i * 4 + 2],
            bounds_xywh[i * 4 + 3]
        );
    }
}

bool docklock_start(uint32_t locked_id) {
    atomic_store(&g_locked_display_id, locked_id);
    if (g_tap != NULL) {
        CGEventTapEnable(g_tap, true);
        return true;
    }

    CGEventMask mask = CGEventMaskBit(kCGEventMouseMoved) | CGEventMaskBit(kCGEventLeftMouseDragged);
    g_tap = CGEventTapCreate(
        kCGSessionEventTap,
        kCGHeadInsertEventTap,
        kCGEventTapOptionDefault,
        mask,
        event_callback,
        NULL
    );
    if (!g_tap) {
        return false;
    }

    g_source = CFMachPortCreateRunLoopSource(kCFAllocatorDefault, g_tap, 0);
    if (!g_source) {
        CFRelease(g_tap);
        g_tap = NULL;
        return false;
    }

    CFRunLoopAddSource(CFRunLoopGetMain(), g_source, kCFRunLoopCommonModes);
    CGEventTapEnable(g_tap, true);
    return true;
}

void docklock_stop(void) {
    atomic_store(&g_locked_display_id, 0);
    if (g_tap) {
        CGEventTapEnable(g_tap, false);
    }
}

void docklock_cleanup(void) {
    atomic_store(&g_locked_display_id, 0);
    if (g_tap) {
        CGEventTapEnable(g_tap, false);
        if (g_source) {
            CFRunLoopRemoveSource(CFRunLoopGetMain(), g_source, kCFRunLoopCommonModes);
            CFRelease(g_source);
            g_source = NULL;
        }
        CFRelease(g_tap);
        g_tap = NULL;
    }
}
