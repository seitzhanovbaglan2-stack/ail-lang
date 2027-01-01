#pragma once
#include "../base.h"
typedef struct objc_method *Method; typedef id (*IMP)(id, SEL, ...);
EXT Class object_getClass(id); EXT const char *class_getName(Class); EXT Class class_getSuperclass(Class); EXT Class objc_getClass(const char *);
EXT Method class_getInstanceMethod(Class, SEL); EXT Method class_getClassMethod(Class, SEL); EXT IMP method_getImplementation(Method); EXT void method_exchangeImplementations(Method, Method); EXT signed char class_addMethod(Class, SEL, IMP, const char *); EXT const char *method_getTypeEncoding(Method);
EXT SEL sel_registerName(const char *); EXT const char *sel_getName(SEL);
enum { OBJC_ASSOCIATION_ASSIGN = 0, OBJC_ASSOCIATION_RETAIN_NONATOMIC = 1, OBJC_ASSOCIATION_COPY_NONATOMIC = 3, OBJC_ASSOCIATION_RETAIN = 01401 };
EXT void objc_setAssociatedObject(id, const void *, id, unsigned long); EXT id objc_getAssociatedObject(id, const void *);
