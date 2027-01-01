// The few things of the C library and of Objective-C that the sample programs use. Written for this project: names and
// numbers are those of the system, the words are our own.
#pragma once
typedef unsigned long size_t; typedef long ssize_t; typedef long ptrdiff_t; typedef long intptr_t; typedef unsigned long uintptr_t;
typedef signed char int8_t; typedef short int16_t; typedef int int32_t; typedef long long int64_t;
typedef unsigned char uint8_t; typedef unsigned short uint16_t; typedef unsigned int uint32_t; typedef unsigned long long uint64_t;
typedef __builtin_va_list va_list;
#define va_start(l, a) __builtin_va_start(l, a)
#define va_end(l) __builtin_va_end(l)
#define va_arg(l, t) __builtin_va_arg(l, t)
#ifndef NULL
#define NULL ((void *)0)
#endif
#ifdef __cplusplus
#define EXT extern "C"
#else
#define EXT extern
#ifndef __bool_true_false_are_defined
#define bool _Bool
#define true 1
#define false 0
#define __bool_true_false_are_defined 1
#endif
#endif
#define INT32_MAX 2147483647
#define INT64_MAX 9223372036854775807LL
#define UINT32_MAX 4294967295U
#define INT_MAX 2147483647
#define INT_MIN (-INT_MAX - 1)
#define LONG_MAX 9223372036854775807L
#define FLT_MAX 3.40282347e+38F
#define DBL_MAX 1.7976931348623157e+308
#define FLT_EPSILON 1.19209290e-7F
#define M_PI 3.14159265358979323846
#define M_PI_2 1.57079632679489661923
#define M_PI_4 0.78539816339744830962
#define M_E 2.71828182845904523536
#define INFINITY __builtin_inff()
#define NAN __builtin_nanf("")
#define isnan(x) __builtin_isnan(x)
#define isinf(x) __builtin_isinf(x)
#define RAND_MAX 2147483647
EXT void *malloc(size_t); EXT void *calloc(size_t, size_t); EXT void *realloc(void *, size_t); EXT void free(void *);
EXT void *memcpy(void *, const void *, size_t); EXT void *memmove(void *, const void *, size_t); EXT void *memset(void *, int, size_t); EXT int memcmp(const void *, const void *, size_t);
EXT size_t strlen(const char *); EXT int strcmp(const char *, const char *); EXT int strncmp(const char *, const char *, size_t); EXT char *strcpy(char *, const char *); EXT char *strncpy(char *, const char *, size_t);
EXT char *strcat(char *, const char *); EXT char *strchr(const char *, int); EXT char *strrchr(const char *, int); EXT char *strstr(const char *, const char *); EXT char *strdup(const char *); EXT char *strtok(char *, const char *);
EXT size_t strlcpy(char *, const char *, size_t); EXT size_t strlcat(char *, const char *, size_t); EXT int strcasecmp(const char *, const char *);
EXT int atoi(const char *); EXT double atof(const char *); EXT long strtol(const char *, char **, int); EXT double strtod(const char *, char **);
EXT int printf(const char *, ...); EXT int sprintf(char *, const char *, ...); EXT int snprintf(char *, size_t, const char *, ...); EXT int sscanf(const char *, const char *, ...); EXT int puts(const char *); EXT int vsnprintf(char *, size_t, const char *, va_list);
typedef struct __sFILE FILE; EXT FILE *__stdoutp, *__stderrp;
#define stdout __stdoutp
#define stderr __stderrp
#define SEEK_SET 0
#define SEEK_CUR 1
#define SEEK_END 2
#define EOF (-1)
EXT FILE *fopen(const char *, const char *); EXT int fclose(FILE *); EXT size_t fread(void *, size_t, size_t, FILE *); EXT size_t fwrite(const void *, size_t, size_t, FILE *); EXT int fprintf(FILE *, const char *, ...); EXT char *fgets(char *, int, FILE *); EXT int fseek(FILE *, long, int); EXT long ftell(FILE *); EXT int feof(FILE *); EXT int fputs(const char *, FILE *); EXT int fgetc(FILE *);
EXT void qsort(void *, size_t, size_t, int (*)(const void *, const void *)); EXT void *bsearch(const void *, const void *, size_t, size_t, int (*)(const void *, const void *));
EXT int rand(void); EXT void srand(unsigned); EXT uint32_t arc4random(void); EXT uint32_t arc4random_uniform(uint32_t); EXT int abs(int); EXT void exit(int) __attribute__((noreturn)); EXT void abort(void) __attribute__((noreturn));
EXT double sin(double), cos(double), tan(double), asin(double), acos(double), atan(double), atan2(double, double), exp(double), log(double), log2(double), log10(double), pow(double, double), sqrt(double), floor(double), ceil(double), round(double), trunc(double), fabs(double), fmod(double, double), hypot(double, double), fmin(double, double), fmax(double, double);
EXT float sinf(float), cosf(float), tanf(float), atan2f(float, float), powf(float, float), sqrtf(float), floorf(float), ceilf(float), roundf(float), fabsf(float), fmodf(float, float), fminf(float, float), fmaxf(float, float), expf(float), logf(float);
EXT int isalpha(int), isdigit(int), isspace(int), isupper(int), islower(int), isalnum(int), toupper(int), tolower(int);
typedef long time_t; struct tm { int tm_sec, tm_min, tm_hour, tm_mday, tm_mon, tm_year, tm_wday, tm_yday, tm_isdst; long tm_gmtoff; char *tm_zone; }; struct timeval { long tv_sec; int tv_usec; };
EXT time_t time(time_t *); EXT struct tm *localtime(const time_t *); EXT struct tm *gmtime(const time_t *); EXT time_t mktime(struct tm *); EXT size_t strftime(char *, size_t, const char *, const struct tm *); EXT unsigned long clock(void); EXT unsigned sleep(unsigned); EXT int usleep(unsigned); EXT int gettimeofday(struct timeval *, void *);
typedef int jmp_buf[48]; EXT int setjmp(jmp_buf) __attribute__((returns_twice)); EXT void longjmp(jmp_buf, int) __attribute__((noreturn));
typedef void *pthread_t; EXT int pthread_create(pthread_t *, const void *, void *(*)(void *), void *); EXT int pthread_join(pthread_t, void **);
typedef struct { long sig; char opaque[56]; } pthread_mutex_t;
#define PTHREAD_MUTEX_INITIALIZER {0x32AAABA7, {0}}
EXT int pthread_mutex_lock(pthread_mutex_t *), pthread_mutex_unlock(pthread_mutex_t *), pthread_mutex_init(pthread_mutex_t *, const void *);
EXT void __assert_rtn(const char *, const char *, int, const char *) __attribute__((noreturn));
#define assert(e) ((e) ? (void)0 : __assert_rtn(__func__, "file", __LINE__, #e))
EXT uint64_t mach_absolute_time(void);
#ifndef MIN
#define MIN(a, b) ({ __typeof__(a) _a = (a); __typeof__(b) _b = (b); _a < _b ? _a : _b; })
#define MAX(a, b) ({ __typeof__(a) _a = (a); __typeof__(b) _b = (b); _a > _b ? _a : _b; })
#define ABS(a) ({ __typeof__(a) _a = (a); _a < 0 ? -_a : _a; })
#endif
