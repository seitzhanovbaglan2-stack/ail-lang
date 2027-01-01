#pragma once
#include "../base.h"
#ifdef __OBJC__
@protocol OS_dispatch_object;
typedef id dispatch_object_t, dispatch_queue_t, dispatch_group_t, dispatch_semaphore_t, dispatch_source_t;
#define _DQ __unsafe_unretained id
#else
typedef void *dispatch_object_t, *dispatch_queue_t, *dispatch_group_t, *dispatch_semaphore_t, *dispatch_source_t;
#endif
typedef void (^dispatch_block_t)(void); typedef void (*dispatch_function_t)(void *); typedef long dispatch_once_t; typedef uint64_t dispatch_time_t;
#define NSEC_PER_SEC 1000000000ull
#define NSEC_PER_MSEC 1000000ull
#define USEC_PER_SEC 1000000ull
#define DISPATCH_TIME_NOW 0ull
#define DISPATCH_TIME_FOREVER (~0ull)
#define DISPATCH_QUEUE_PRIORITY_DEFAULT 0
#define DISPATCH_QUEUE_PRIORITY_HIGH 2
#define DISPATCH_QUEUE_PRIORITY_LOW (-2)
#define DISPATCH_QUEUE_PRIORITY_BACKGROUND (-32768)
#define DISPATCH_QUEUE_SERIAL NULL
#define QOS_CLASS_USER_INITIATED 0x19
#define QOS_CLASS_BACKGROUND 0x09
struct dispatch_queue_s; struct dispatch_source_type_s;
EXT struct dispatch_queue_s _dispatch_main_q; EXT const struct dispatch_source_type_s _dispatch_source_type_timer;
#define DISPATCH_SOURCE_TYPE_TIMER (&_dispatch_source_type_timer)
#ifdef __OBJC__
#define dispatch_get_main_queue() ((__bridge dispatch_queue_t)&_dispatch_main_q)
#define DISPATCH_QUEUE_CONCURRENT ((__bridge id)(void *)&_dispatch_main_q)
#define _RET __attribute__((ns_returns_retained))
#else
#define dispatch_get_main_queue() ((dispatch_queue_t)&_dispatch_main_q)
#define _RET
#endif
EXT dispatch_queue_t dispatch_get_global_queue(long, unsigned long); EXT dispatch_queue_t dispatch_queue_create(const char *, void *) _RET;
EXT void dispatch_async(dispatch_queue_t, dispatch_block_t); EXT void dispatch_sync(dispatch_queue_t, dispatch_block_t); EXT void dispatch_after(dispatch_time_t, dispatch_queue_t, dispatch_block_t); EXT void dispatch_once(dispatch_once_t *, dispatch_block_t);
EXT dispatch_time_t dispatch_time(dispatch_time_t, int64_t); EXT void dispatch_apply(size_t, dispatch_queue_t, void (^)(size_t));
EXT dispatch_group_t dispatch_group_create(void) _RET; EXT void dispatch_group_enter(dispatch_group_t), dispatch_group_leave(dispatch_group_t), dispatch_group_async(dispatch_group_t, dispatch_queue_t, dispatch_block_t), dispatch_group_notify(dispatch_group_t, dispatch_queue_t, dispatch_block_t); EXT long dispatch_group_wait(dispatch_group_t, dispatch_time_t);
EXT dispatch_semaphore_t dispatch_semaphore_create(long) _RET; EXT long dispatch_semaphore_signal(dispatch_semaphore_t), dispatch_semaphore_wait(dispatch_semaphore_t, dispatch_time_t);
EXT dispatch_source_t dispatch_source_create(const struct dispatch_source_type_s *, uintptr_t, unsigned long, dispatch_queue_t) _RET; EXT void dispatch_source_set_timer(dispatch_source_t, dispatch_time_t, uint64_t, uint64_t), dispatch_source_set_event_handler(dispatch_source_t, dispatch_block_t), dispatch_source_cancel(dispatch_source_t), dispatch_resume(dispatch_object_t), dispatch_suspend(dispatch_object_t);
