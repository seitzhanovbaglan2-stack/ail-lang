// What Foundation does, compared with what the documentation of Apple says. Prints one line for everything that is wrong.
#import <Foundation/Foundation.h>
#import <objc/runtime.h>
int good, bad;
#ifdef TRACE
#define T(w) NSLog(@"- %@", w)
#else
#define T(w)
#endif
void ok(NSString *what, BOOL right) { T(what); if (right) good++; else { bad++; NSLog(@"BAD %@", what); } }
void same(NSString *what, id got, id want) { T(what); if (got == want || [got isEqual:want]) good++; else { bad++; NSLog(@"BAD %@: got <%@> want <%@>", what, got, want); } }
#define S(w, ...) same(w, __VA_ARGS__)
void num(NSString *what, long long a, long long b) { T(what); if (a == b) good++; else { bad++; NSLog(@"BAD %@: got %lld want %lld", what, a, b); } }
#define N(w, ...) num(w, __VA_ARGS__)
#define F(f, ...) [NSString stringWithFormat:f, ##__VA_ARGS__]

@interface Pet : NSObject <NSCoding, NSCopying>
@property (nonatomic, copy) NSString *name; @property (nonatomic) int age; @property (nonatomic) double weight; @property (nonatomic) BOOL kind; @property (nonatomic, strong) Pet *friend_; @property (nonatomic, weak) Pet *boss;
+ (instancetype)named:(NSString *)n age:(int)a;
@end
static int gone;
@implementation Pet
+ (instancetype)named:(NSString *)n age:(int)a { Pet *p = [self new]; p.name = n; p.age = a; p.weight = a * 1.5; return p; }
- (void)dealloc { gone++; }
- (NSString *)description { return F(@"%@(%d)", _name, _age); }
- (void)encodeWithCoder:(NSCoder *)c { [c encodeObject:_name forKey:@"n"]; [c encodeInteger:_age forKey:@"a"]; [c encodeDouble:_weight forKey:@"w"]; [c encodeBool:_kind forKey:@"k"]; [c encodeObject:_friend_ forKey:@"f"]; }
- (instancetype)initWithCoder:(NSCoder *)c { if ((self = [super init])) { _name = [c decodeObjectForKey:@"n"]; _age = (int)[c decodeIntegerForKey:@"a"]; _weight = [c decodeDoubleForKey:@"w"]; _kind = [c decodeBoolForKey:@"k"]; _friend_ = [c decodeObjectForKey:@"f"]; } return self; }
- (id)copyWithZone:(NSZone *)z { Pet *p = [[self class] new]; p.name = _name; p.age = _age; return p; }
- (BOOL)isEqual:(id)o { return [o isKindOfClass:[Pet class]] && [((Pet *)o).name isEqual:_name] && ((Pet *)o).age == _age; }
- (NSUInteger)hash { return _name.hash ^ _age; }
@end
@interface Dog : Pet { NSMutableArray *_seen; } @property (nonatomic, readonly) NSArray *seen; - (NSString *)say; @end
@implementation Dog
- (instancetype)init { if ((self = [super init])) _seen = [NSMutableArray new]; return self; }
- (NSString *)say { return @"wau"; }
- (NSString *)description { return [@"Dog " stringByAppendingString:[super description]]; }
- (void)observeValueForKeyPath:(NSString *)k ofObject:(id)o change:(NSDictionary *)c context:(void *)x { [_seen addObject:F(@"%@ %@>%@", k, c[NSKeyValueChangeOldKey], c[NSKeyValueChangeNewKey])]; }
- (void)noted:(NSNotification *)n { [_seen addObject:F(@"%@ %@ %@", n.name, n.object, n.userInfo[@"x"])]; }
- (void)ticked:(NSTimer *)t { [_seen addObject:t.userInfo]; if (_seen.count >= 3) [t invalidate]; }
@end
@interface NSObject (Nobody) - (void)fly; @end
@interface NSString (More) - (NSString *)twice; @end
@implementation NSString (More) - (NSString *)twice { return [self stringByAppendingString:self]; } @end
@protocol Runner <NSObject> - (void)run; @optional - (void)rest; @end
@interface Man : NSObject <Runner> - (void)check:(int)n; @end
@implementation Man - (void)check:(int)n { NSAssert(n == 2, @"no %d", 3); } - (void)run {} - (NSString *)first { return @"first"; } - (NSString *)second { return @"second"; } @end

static void texts(void) {
    S(@"format", F(@"%d %5.2f %@ %s %c %x %05d %-4d| %%", -5, 3.14159, @"hi", "c", 'z', 255, 42, 7), @"-5  3.14 hi c z ff 00042 7   | %");
    S(@"format2", F(@"%ld %lu %lld %@ %@", -1L, 3000000000UL, 1LL << 40, @[@1, @"a b"], nil), F(@"-1 3000000000 1099511627776 (\n    1,\n    \"a b\"\n) (null)"));
    S(@"format3", F(@"%2$@ %1$@", @"a", @"b"), @"b a");
    S(@"star", F(@"%*d|%.*f", 5, 42, 2, 1.005), @"   42|1.00");
    NSString *k = @"Сәлем, 世界 😀!";
    N(@"length", k.length, 13); N(@"char", [k characterAtIndex:7], 0x4E16); N(@"pair", [k characterAtIndex:10], 0xD83D); S(@"sub", [k substringFromIndex:7], @"世界 😀!"); S(@"sub2", [k substringWithRange:NSMakeRange(1, 3)], @"әле");
    N(@"utf8", strlen(k.UTF8String), 24); N(@"bytes", [k lengthOfBytesUsingEncoding:NSUTF8StringEncoding], 24);
    S(@"upper", [@"сәлем abc" uppercaseString], @"СӘЛЕМ ABC"); S(@"cap", [@"hello wOrld" capitalizedString], @"Hello World");
    NSRange r = [@"abcabc" rangeOfString:@"ca"]; N(@"range", r.location * 10 + r.length, 22); r = [@"abcabc" rangeOfString:@"bc" options:NSBackwardsSearch]; N(@"back", r.location, 4); r = [@"abc" rangeOfString:@"x"]; ok(@"none", r.location == NSNotFound && r.length == 0); r = [@"xABx" rangeOfString:@"ab" options:NSCaseInsensitiveSearch]; N(@"case", r.location, 1);
    S(@"split", [@"a,b,,c" componentsSeparatedByString:@","], (@[@"a", @"b", @"", @"c"])); S(@"join", [@[@1, @2.5, @"x"] componentsJoinedByString:@"-"], @"1-2.5-x");
    S(@"trim", [@"  \n x y \t" stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]], @"x y");
    S(@"sets", [@"a1b22c" componentsSeparatedByCharactersInSet:[NSCharacterSet decimalDigitCharacterSet]], (@[@"a", @"b", @"", @"c"]));
    S(@"replace", [@"aXbX" stringByReplacingOccurrencesOfString:@"X" withString:@"--"], @"a--b--"); S(@"replace2", [@"abcdef" stringByReplacingCharactersInRange:NSMakeRange(1, 2) withString:@"_"], @"a_def");
    S(@"rx", [@"a1b22" stringByReplacingOccurrencesOfString:@"[0-9]+" withString:@"<$0>" options:NSRegularExpressionSearch range:NSMakeRange(0, 5)], @"a<1>b<22>");
    S(@"pad", [@"7" stringByPaddingToLength:4 withString:@".-" startingAtIndex:1], @"7-.-"); N(@"int", [@" 42abc" intValue], 42); N(@"int2", [@"99999999999" intValue], 2147483647); ok(@"double", [@"3.25e2x" doubleValue] == 325); ok(@"bool", [@"YES" boolValue] && ![@"no" boolValue] && [@"1" boolValue]);
    N(@"cmp", [@"a" compare:@"b"], -1); N(@"cmp2", [@"B" caseInsensitiveCompare:@"a"], 1); N(@"num", [@"file10" compare:@"file9" options:NSNumericSearch], 1); ok(@"prefix", [@"abc" hasPrefix:@"ab"] && ![@"abc" hasSuffix:@"ab"] && [@"abc" containsString:@"bc"]);
    S(@"path", [@"/a/b/c.txt" lastPathComponent], @"c.txt"); S(@"ext", [@"/a/b/c.txt" pathExtension], @"txt"); S(@"dir", [@"/a/b/c.txt" stringByDeletingLastPathComponent], @"/a/b"); S(@"add", [@"/a" stringByAppendingPathComponent:@"b"], @"/a/b"); S(@"noext", [@"/a/c.txt" stringByDeletingPathExtension], @"/a/c"); S(@"comps", [@"/a/b" pathComponents], (@[@"/", @"a", @"b"]));
    S(@"percent", [@"a b&ү" stringByAddingPercentEncodingWithAllowedCharacters:[NSCharacterSet URLQueryAllowedCharacterSet]], @"a%20b&%D2%AF"); S(@"unpercent", [@"a%20%D2%AF" stringByRemovingPercentEncoding], @"a ү"); S(@"cat", [@"ab" twice], @"abab");
    NSMutableString *m = [NSMutableString stringWithString:@"abc"]; [m appendString:@"d"]; [m appendFormat:@"%d", 5]; [m insertString:@"_" atIndex:1]; [m deleteCharactersInRange:NSMakeRange(0, 1)]; S(@"mutable", m, @"_bcd5"); N(@"count", [m replaceOccurrencesOfString:@"c" withString:@"CC" options:0 range:NSMakeRange(0, m.length)], 1); S(@"mutable2", m, @"_bCCd5"); NSString *c = [m copy]; [m setString:@"z"]; S(@"copy", c, @"_bCCd5");
    __block int n = 0; NSMutableArray *w = [NSMutableArray new]; [@"Hello, big world" enumerateSubstringsInRange:NSMakeRange(0, 16) options:NSStringEnumerationByWords usingBlock:^(NSString *s, NSRange a, NSRange b, BOOL *stop) { [w addObject:s]; if (++n == 2) *stop = YES; }]; S(@"words", w, (@[@"Hello", @"big"]));
    ok(@"tagged", [@"abc" isEqual:F(@"a%@", @"bc")] && [@"abc" hash] == [F(@"a%@", @"bc") hash]); S(@"desc", [@"x" description], @"x"); S(@"utf", [[NSString alloc] initWithData:[@"қаз" dataUsingEncoding:NSUTF8StringEncoding] encoding:NSUTF8StringEncoding], @"қаз");
    unichar u[] = {0x41, 0x4D9, 0xD83D, 0xDE00}; S(@"chars", [NSString stringWithCharacters:u length:4], @"Aә😀"); S(@"escape", (F(@"%@", @[@"қ", @"a-b"])), @"(\n    \"\\U049b\",\n    \"a-b\"\n)");
}
static void lists(void) {
    NSArray *a = @[@3, @1, @2]; N(@"count", a.count, 3); S(@"index", a[1], @1); S(@"sorted", [a sortedArrayUsingSelector:@selector(compare:)], (@[@1, @2, @3])); S(@"block", [a sortedArrayUsingComparator:^(id x, id y) { return [y compare:x]; }], (@[@3, @2, @1])); N(@"find", [a indexOfObject:@2], 2); ok(@"nofind", [a indexOfObject:@9] == NSNotFound); S(@"first", a.firstObject, @3); S(@"last", @[].lastObject, nil);
    int sum = 0; for (NSNumber *x in a) sum += x.intValue; N(@"for", sum, 6); S(@"rev", a.reverseObjectEnumerator.allObjects, (@[@2, @1, @3]));
    S(@"sum", [a valueForKeyPath:@"@sum.self"], @6); S(@"max", [a valueForKeyPath:@"@max.self"], @3); S(@"kvc", [@[@"a", @"bb"] valueForKey:@"length"], (@[@1, @2]));
    NSMutableArray *m = [a mutableCopy]; [m addObject:@4]; [m insertObject:@0 atIndex:0]; [m removeObjectAtIndex:1]; m[1] = @7; [m exchangeObjectAtIndex:0 withObjectAtIndex:2]; S(@"mutable", m, (@[@2, @7, @0, @4])); [m removeObject:@7]; [m removeLastObject]; S(@"mutable2", m, (@[@2, @0]));
    [m removeAllObjects]; for (int i = 0; i < 1000; i++) [m addObject:@(i * 7919 % 1000)]; [m sortUsingComparator:^(id x, id y) { return [x compare:y]; }]; BOOL right = YES; for (int i = 0; i < 1000; i++) if ([m[i] intValue] != i) right = NO; ok(@"thousand", right); [m filterUsingPredicate:[NSPredicate predicateWithFormat:@"intValue %% 1 == 0 OR SELF < 5"]]; 
    S(@"block2", [a filteredArrayUsingPredicate:[NSPredicate predicateWithBlock:^BOOL(id o, NSDictionary *b) { return [o intValue] > 1; }]], (@[@3, @2])); __block NSUInteger at = 99; [a enumerateObjectsUsingBlock:^(id o, NSUInteger i, BOOL *stop) { if ([o isEqual:@1]) { at = i; *stop = YES; } }]; N(@"enum", at, 1); S(@"sub", [a subarrayWithRange:NSMakeRange(1, 2)], (@[@1, @2])); N(@"test", [a indexOfObjectPassingTest:^BOOL(id o, NSUInteger i, BOOL *stop) { return [o intValue] == 2; }], 2);
    NSDictionary *d = @{@"a": @1, @"b": @[@2], @5: @"five"}; N(@"dcount", d.count, 3); S(@"key", d[@"b"], @[@2]); S(@"key2", d[@5], @"five"); S(@"nokey", d[@"zz"], nil); S(@"equal", d, (@{@5: @"five", @"b": @[@2], @"a": @1})); S(@"keys", [[@{@"y": @1, @"x": @2} allKeys] sortedArrayUsingSelector:@selector(compare:)], (@[@"x", @"y"])); S(@"byvalue", ([@{@"p": @3, @"q": @1, @"r": @2} keysSortedByValueUsingComparator:^(id x, id y) { return [x compare:y]; }]), (@[@"q", @"r", @"p"]));
    NSMutableDictionary *e = [NSMutableDictionary new]; e[@"k"] = @"v"; e[@"n"] = @2; e[@"k"] = nil; [e setObject:@3 forKey:@"n"]; S(@"mdict", e, @{@"n": @3}); [e addEntriesFromDictionary:@{@"z": @1}]; [e removeObjectForKey:@"n"]; S(@"mdict2", e, @{@"z": @1}); int q = 0; for (NSString *k in d) q += [[k description] length]; N(@"dfor", q, 3); S(@"desc", F(@"%@", @{@"a": @{@"b": @"c d"}}), @"{\n    a =     {\n        b = \"c d\";\n    };\n}");
    NSMutableSet *s = [NSMutableSet setWithArray:@[@1, @2, @2, @3]]; N(@"set", s.count, 3); [s minusSet:[NSSet setWithObject:@2]]; ok(@"set2", ![s containsObject:@2] && [s containsObject:@1]); ok(@"set3", [[NSSet setWithObjects:@1, @3, nil] isEqualToSet:s]); NSCountedSet *t = [NSCountedSet new]; [t addObject:@"a"]; [t addObject:@"a"]; N(@"counted", [t countForObject:@"a"], 2);
    NSMutableIndexSet *i = [NSMutableIndexSet indexSetWithIndexesInRange:NSMakeRange(2, 3)]; [i addIndex:9]; [i removeIndex:3]; N(@"iset", i.count * 100 + i.firstIndex * 10 + i.lastIndex, 329); S(@"at", [@[@0, @1, @2, @3] objectsAtIndexes:[NSIndexSet indexSetWithIndex:2]], @[@2]);
    @try { [a objectAtIndex:7]; ok(@"range", NO); } @catch (NSException *x) { S(@"range", x.name, NSRangeException); } @try { [m addObject:nil]; ok(@"nil", NO); } @catch (NSException *x) { S(@"nil", x.name, NSInvalidArgumentException); }
    N(@"objs", [NSArray arrayWithObjects:@1, @2, nil].count, 2); S(@"dobjs", [NSDictionary dictionaryWithObjectsAndKeys:@1, @"a", @2, @"b", nil], (@{@"a": @1, @"b": @2}));
    NSArray *pets = @[[Pet named:@"B" age:2], [Pet named:@"a" age:2], [Pet named:@"C" age:1]]; NSArray *z = [pets sortedArrayUsingDescriptors:@[[NSSortDescriptor sortDescriptorWithKey:@"age" ascending:NO], [NSSortDescriptor sortDescriptorWithKey:@"name" ascending:YES selector:@selector(caseInsensitiveCompare:)]]]; S(@"descriptors", [z valueForKey:@"name"], (@[@"a", @"B", @"C"]));
    S(@"predicate", [[pets filteredArrayUsingPredicate:[NSPredicate predicateWithFormat:@"age > %d AND name CONTAINS[c] %@", 1, @"A"]] valueForKey:@"name"], @[@"a"]); S(@"predicate2", [[pets filteredArrayUsingPredicate:[NSPredicate predicateWithFormat:@"%K IN %@", @"name", @[@"B", @"C"]]] valueForKey:@"name"], (@[@"B", @"C"])); S(@"predicate3", [@[@"abc", @"xbz", @"q"] filteredArrayUsingPredicate:[NSPredicate predicateWithFormat:@"NOT (SELF LIKE '?b*') || SELF == 'abc'"]], (@[@"abc", @"q"])); S(@"unique", [pets valueForKeyPath:@"@distinctUnionOfObjects.age"], (@[@2, @1]));
}
static void numbers(void) {
    S(@"n1", [@1 stringValue], @"1"); S(@"n2", [@1.5 description], @"1.5"); S(@"n3", F(@"%@ %@ %@", @YES, @0.1, @1e20), @"1 0.1 1e+20"); S(@"n4", F(@"%@", @(0.1f)), @"0.1"); ok(@"n5", [@1 isEqual:@1.0] && [@1 hash] == [@1.0 hash]); N(@"n6", [@3.99 intValue], 3); N(@"n7", [@2 compare:@10], -1); S(@"n8", F(@"%@", @(1.0 / 3)), @"0.3333333333333333"); S(@"n9", F(@"%@ %@", @(123456789012LL), @(-0.5)), @"123456789012 -0.5");
    NSNumberFormatter *f = [NSNumberFormatter new]; f.numberStyle = NSNumberFormatterDecimalStyle; S(@"dec", [f stringFromNumber:@1234567.891], @"1,234,567.891"); S(@"dec2", [f stringFromNumber:@-1234.56789], @"-1,234.568"); f.minimumFractionDigits = 2; f.maximumFractionDigits = 2; S(@"dec3", [f stringFromNumber:@5], @"5.00"); S(@"dec4", [f stringFromNumber:@0.125], @"0.12"); S(@"parse", [f numberFromString:@"1,234.5"], @1234.5); S(@"parse2", [f numberFromString:@"abc"], nil);
    f = [NSNumberFormatter new]; f.numberStyle = NSNumberFormatterCurrencyStyle; S(@"cur", [f stringFromNumber:@1234.5], @"$1,234.50"); f = [NSNumberFormatter new]; f.numberStyle = NSNumberFormatterPercentStyle; S(@"pct", [f stringFromNumber:@0.256], @"26%"); f = [NSNumberFormatter new]; f.positiveFormat = @"#,##0.0#"; S(@"form", [f stringFromNumber:@1234.567], @"1,234.57"); f = [NSNumberFormatter new]; f.numberStyle = NSNumberFormatterSpellOutStyle; S(@"spell", [f stringFromNumber:@142], @"one hundred forty-two"); f = [NSNumberFormatter new]; f.minimumIntegerDigits = 3; S(@"zeros", [f stringFromNumber:@7], @"007");
    NSRange r = [[NSValue valueWithRange:NSMakeRange(3, 4)] rangeValue]; N(@"value", r.location * 10 + r.length, 34); S(@"bytes", [NSByteCountFormatter stringFromByteCount:1500000 countStyle:0], @"1.5 MB"); CGSize z = {2, 3}, y; [[NSValue valueWithBytes:&z objCType:@encode(CGSize)] getValue:&y]; ok(@"value2", y.width == 2 && y.height == 3);
}
static void dates(void) {
    NSDate *d = [NSDate dateWithTimeIntervalSince1970:1700000000]; NSDateFormatter *f = [NSDateFormatter new]; f.timeZone = [NSTimeZone timeZoneForSecondsFromGMT:0]; f.dateFormat = @"yyyy-MM-dd HH:mm:ss"; S(@"date", [f stringFromDate:d], @"2023-11-14 22:13:20"); S(@"back", [f dateFromString:@"2023-11-14 22:13:20"], d); S(@"bad", [f dateFromString:@"garbage"], nil); f.dateFormat = @"EEEE, d MMMM yyyy 'at' h:mm a"; S(@"date2", [f stringFromDate:d], @"Tuesday, 14 November 2023 at 10:13 PM"); S(@"desc", d.description, @"2023-11-14 22:13:20 +0000");
    f = [NSDateFormatter new]; f.timeZone = [NSTimeZone timeZoneForSecondsFromGMT:3600]; f.dateStyle = NSDateFormatterMediumStyle; f.timeStyle = NSDateFormatterShortStyle; S(@"style", [f stringFromDate:d], @"Nov 14, 2023, 11:13 PM"); f.timeStyle = NSDateFormatterNoStyle; f.dateStyle = NSDateFormatterShortStyle; S(@"style2", [f stringFromDate:d], @"11/14/23");
    NSCalendar *c = [NSCalendar currentCalendar]; c.timeZone = [NSTimeZone timeZoneForSecondsFromGMT:0]; NSDateComponents *p = [c components:NSCalendarUnitYear | NSCalendarUnitMonth | NSCalendarUnitDay | NSCalendarUnitHour | NSCalendarUnitWeekday fromDate:d]; N(@"parts", p.year * 10000 + p.month * 100 + p.day, 20231114); N(@"wday", p.weekday * 100 + p.hour, 322); N(@"unset", p.minute, NSIntegerMax);
    p = [NSDateComponents new]; p.year = 2024; p.month = 2; p.day = 29; NSDate *e = [c dateFromComponents:p]; ok(@"from", e.timeIntervalSince1970 == 1709164800); S(@"addmonth", [c dateByAddingUnit:NSCalendarUnitMonth value:12 toDate:e options:0].description, @"2025-02-28 00:00:00 +0000"); S(@"addday", [c dateByAddingUnit:NSCalendarUnitDay value:-60 toDate:e options:0].description, @"2023-12-31 00:00:00 +0000"); p = [c components:NSCalendarUnitMonth | NSCalendarUnitDay fromDate:d toDate:e options:0]; N(@"between", p.month * 100 + p.day, 314); p = [c components:NSCalendarUnitDay fromDate:e toDate:d options:0]; N(@"between2", p.day, -106); N(@"month", [c rangeOfUnit:NSCalendarUnitDay inUnit:NSCalendarUnitMonth forDate:e].length, 29); ok(@"today", [c isDateInToday:[NSDate date]] && ![c isDateInToday:d]); ok(@"since", [e timeIntervalSinceDate:d] == 9164800); N(@"dcmp", [d compare:e], -1);
}
static void objects(void) {
    @autoreleasepool { Pet *a = [Pet named:@"A" age:1]; __weak Pet *w = a; a.boss = a; ok(@"weak", w == a); gone = 0; a = nil; } ok(@"gone", gone == 1);
    gone = 0; __weak Pet *weak; @autoreleasepool { Pet *b = [Pet named:@"B" age:2]; b.friend_ = [Pet named:@"C" age:3]; weak = b.friend_; } N(@"gone2", gone, 2); ok(@"weak2", weak == nil);
    Dog *d = [Dog named:@"Rex" age:4]; S(@"desc", F(@"%@", d), @"Dog Rex(4)"); ok(@"kind", [d isKindOfClass:[Pet class]] && ![d isMemberOfClass:[Pet class]] && [d respondsToSelector:@selector(say)] && ![d respondsToSelector:@selector(count)]); S(@"perform", [d performSelector:@selector(say)], @"wau"); S(@"cls", NSStringFromClass([d class]), @"Dog"); ok(@"cls2", NSClassFromString(@"Dog") == [d class] && NSClassFromString(@"Nope") == nil && [d superclass] == [Pet class]); S(@"sel", NSStringFromSelector(@selector(say)), @"say"); S(@"sel2", [d performSelector:NSSelectorFromString(@"say")], @"wau");
    ok(@"proto", [Man conformsToProtocol:@protocol(Runner)] && [[Man new] conformsToProtocol:@protocol(NSObject)] && ![d conformsToProtocol:@protocol(Runner)] && [[Man new] respondsToSelector:@selector(run)] && ![[Man new] respondsToSelector:@selector(rest)]);
    S(@"kvc", [d valueForKey:@"age"], @4); [d setValue:@9 forKey:@"age"]; N(@"kvc2", d.age, 9); [d setValue:@2.5 forKey:@"weight"]; ok(@"kvc3", d.weight == 2.5); d.friend_ = [Pet named:@"F" age:1]; S(@"kvc4", [d valueForKeyPath:@"friend_.name"], @"F"); [d setValue:@"G" forKeyPath:@"friend_.name"]; S(@"kvc5", d.friend_.name, @"G"); @try { [d valueForKey:@"nothing"]; ok(@"kvc6", NO); } @catch (NSException *x) { S(@"kvc6", x.name, @"NSUnknownKeyException"); }
    Pet *p = [Pet named:@"P" age:1]; [p addObserver:d forKeyPath:@"age" options:NSKeyValueObservingOptionNew | NSKeyValueObservingOptionOld context:NULL]; p.age = 2; p.age = 3; [p removeObserver:d forKeyPath:@"age"]; p.age = 4; S(@"kvo", d.seen, (@[@"age 1>2", @"age 2>3"]));
    @try { [(id)d fly]; ok(@"unknown", NO); } @catch (NSException *x) { ok(@"unknown", [x.reason containsString:@"unrecognized selector"]); } @finally { good++; } @try { @try { [NSException raise:@"Mine" format:@"n %d", 5]; } @finally { gone = -1; } } @catch (NSException *x) { S(@"raise", F(@"%@ %@", x.name, x.reason), @"Mine n 5"); } N(@"finally", gone, -1); @try { @throw [Pet named:@"T" age:1]; } @catch (NSString *s) { ok(@"catch", NO); } @catch (Pet *q) { S(@"catch", q.name, @"T"); }
    Method a = class_getInstanceMethod([Man class], @selector(first)), b = class_getInstanceMethod([Man class], @selector(second)); method_exchangeImplementations(a, b); S(@"swizzle", [[Man new] performSelector:@selector(first)], @"second"); static char key; objc_setAssociatedObject(d, &key, @"assoc", OBJC_ASSOCIATION_RETAIN_NONATOMIC); S(@"assoc", objc_getAssociatedObject(d, &key), @"assoc");
    Pet *q = [p copy]; ok(@"copy", q != p && [q isEqual:p]); S(@"asKey", (@{p: @1})[q], @1); int x = 5; __block int y = 0; int (^add)(int) = ^(int z) { y += z; return x + z; }; x = 100; N(@"blk", add(1) + add(2), 13); N(@"blk2", y, 3); NSMutableArray *bs = [NSMutableArray new]; for (int i = 0; i < 3; i++) [bs addObject:^{ return i * i; }]; int t = 0; for (int (^z)(void) in bs) t += z(); N(@"blks", t, 5);
    @try { [[Man new] check:1]; } @catch (NSException *z) { S(@"assert", z.reason, @"no 3"); }
}
static void files(void) {
    NSFileManager *m = [NSFileManager defaultManager]; NSString *doc = NSSearchPathForDirectoriesInDomains(NSDocumentDirectory, NSUserDomainMask, YES)[0], *f = [doc stringByAppendingPathComponent:@"t.txt"], *g = [doc stringByAppendingPathComponent:@"sub/deep"]; NSError *e = nil;
    ok(@"write", [@"сәлем" writeToFile:f atomically:YES encoding:NSUTF8StringEncoding error:&e] && e == nil); S(@"read", [NSString stringWithContentsOfFile:f encoding:NSUTF8StringEncoding error:NULL], @"сәлем"); ok(@"no", [NSString stringWithContentsOfFile:@"/x" encoding:4 error:&e] == nil && e.code == 260); ok(@"mk", [m createDirectoryAtPath:g withIntermediateDirectories:YES attributes:nil error:NULL]); BOOL dir = NO; ok(@"dir", [m fileExistsAtPath:g isDirectory:&dir] && dir); [@{@"a": @1, @"d": [NSDate dateWithTimeIntervalSince1970:0], @"b": [@"xy" dataUsingEncoding:4]} writeToFile:[g stringByAppendingPathComponent:@"p.plist"] atomically:YES]; NSDictionary *d = [NSDictionary dictionaryWithContentsOfFile:[g stringByAppendingPathComponent:@"p.plist"]]; S(@"plist", d, (@{@"a": @1, @"d": [NSDate dateWithTimeIntervalSince1970:0], @"b": [@"xy" dataUsingEncoding:4]})); S(@"list", [[m contentsOfDirectoryAtPath:doc error:NULL] sortedArrayUsingSelector:@selector(compare:)], (@[@"sub", @"t.txt"])); N(@"size", [m attributesOfItemAtPath:f error:NULL].fileSize, 10); ok(@"move", [m moveItemAtPath:f toPath:[doc stringByAppendingPathComponent:@"u.txt"] error:NULL] && ![m fileExistsAtPath:f]); ok(@"rm", [m removeItemAtPath:[doc stringByAppendingPathComponent:@"sub"] error:NULL] && ![m fileExistsAtPath:g]);
    NSUserDefaults *u = [NSUserDefaults standardUserDefaults]; [u registerDefaults:@{@"r": @5}]; N(@"reg", [u integerForKey:@"r"], 5); [u setInteger:7 forKey:@"r"]; [u setObject:@[@"x"] forKey:@"l"]; [u setBool:YES forKey:@"b"]; [u setDouble:1.25 forKey:@"dd"]; [u setFloat:2.5f forKey:@"ff"]; ok(@"ud", [u integerForKey:@"r"] == 7 && [u boolForKey:@"b"] && [u doubleForKey:@"dd"] == 1.25 && [u floatForKey:@"ff"] == 2.5f && [[u arrayForKey:@"l"] isEqual:@[@"x"]] && [u stringForKey:@"q"] == nil); [u synchronize]; [u removeObjectForKey:@"r"]; N(@"ud2", [u integerForKey:@"r"], 5);
    NSBundle *b = [NSBundle mainBundle]; S(@"id", b.bundleIdentifier, @"kz.ail.test"); S(@"res", [NSString stringWithContentsOfFile:[b pathForResource:@"a" ofType:@"txt"] encoding:4 error:NULL], @"file a\nline 2\n"); S(@"nores", [b pathForResource:@"zz" ofType:@"txt"], nil); S(@"loc", NSLocalizedString(@"hello", nil), @"Hello, \"you\""); S(@"loc2", NSLocalizedString(@"other", nil), @"other");
    FILE *h = fopen([doc stringByAppendingPathComponent:@"c.bin"].UTF8String, "w"); fprintf(h, "%d-%s\n", 12, "ab"); fwrite("xyz", 1, 3, h); fclose(h); h = fopen([doc stringByAppendingPathComponent:@"c.bin"].UTF8String, "r"); char buf[32]; fgets(buf, 32, h); N(@"fgets", strcmp(buf, "12-ab\n"), 0); N(@"fread", fread(buf, 1, 32, h), 3); fseek(h, 0, SEEK_END); N(@"ftell", ftell(h), 9); fclose(h); ok(@"nofile", fopen("/nothing", "r") == NULL);
    Pet *p = [Pet named:@"Аю" age:7]; p.kind = YES; p.friend_ = [Pet named:@"Q" age:1]; NSArray *a = [NSKeyedUnarchiver unarchiveObjectWithData:[NSKeyedArchiver archivedDataWithRootObject:@[p, @{@"k": @2.5}, p]]]; S(@"arc", a, (@[p, @{@"k": @2.5}, p])); ok(@"arc2", a[0] == a[2] && ((Pet *)a[0]).kind && ((Pet *)a[0]).weight == 10.5 && [((Pet *)a[0]).friend_.name isEqual:@"Q"]);
}
static void data(void) {
    NSData *j = [NSJSONSerialization dataWithJSONObject:@{@"a": @[@1, @2.5, @YES, [NSNull null], @"q\"/\n"]} options:0 error:NULL]; S(@"json", [[NSString alloc] initWithData:j encoding:4], @"{\"a\":[1,2.5,true,null,\"q\\\"\\/\\n\"]}"); NSDictionary *d = [NSJSONSerialization JSONObjectWithData:[@"{\"x\": {\"y\": [1, -2e3, \"\\u049b\\n\"]}, \"t\": true, \"n\": null}" dataUsingEncoding:4] options:0 error:NULL]; S(@"json2", d[@"x"][@"y"], (@[@1, @-2000, @"қ\n"])); ok(@"json3", [d[@"t"] boolValue] && d[@"n"] == [NSNull null]); NSError *e = nil; ok(@"json4", [NSJSONSerialization JSONObjectWithData:[@"{bad" dataUsingEncoding:4] options:0 error:&e] == nil && e.code == 3840); S(@"pretty", [[NSString alloc] initWithData:[NSJSONSerialization dataWithJSONObject:@{@"a": @1} options:NSJSONWritingPrettyPrinted error:NULL] encoding:4], @"{\n  \"a\" : 1\n}"); ok(@"valid", ![NSJSONSerialization isValidJSONObject:@{@1: @2}]);
    NSMutableData *m = [NSMutableData dataWithLength:2]; ((char *)m.mutableBytes)[1] = 65; [m appendBytes:"bc" length:2]; S(@"mdata", m, [NSData dataWithBytes:"\0Abc" length:4]); N(@"byte", ((const char *)m.bytes)[2], 'b'); S(@"b64", [[@"Hello!" dataUsingEncoding:4] base64EncodedStringWithOptions:0], @"SGVsbG8h"); S(@"b642", [[NSData alloc] initWithBase64EncodedString:@"SGk=" options:0], [@"Hi" dataUsingEncoding:4]); S(@"ddesc", [[@"abcde" dataUsingEncoding:4] description], @"<61626364 65>");
    NSRegularExpression *r = [NSRegularExpression regularExpressionWithPattern:@"(\\w+)@(\\w+)" options:0 error:NULL]; NSString *s = @"қ a@b, cc@dd"; NSArray *l = [r matchesInString:s options:0 range:NSMakeRange(0, s.length)]; N(@"rx", l.count, 2); S(@"rx2", [s substringWithRange:[l[1] rangeAtIndex:2]], @"dd"); S(@"rx3", [r stringByReplacingMatchesInString:s options:0 range:NSMakeRange(0, s.length) withTemplate:@"$2.$1"], @"қ b.a, dd.cc"); NSURL *u = [NSURL URLWithString:@"https://a.kz:8080/p/q.html?x=1&y=2#f"]; S(@"url", (@[u.scheme, u.host, u.port, u.path, u.query, u.fragment, u.lastPathComponent, u.pathExtension]), (@[@"https", @"a.kz", @8080, @"/p/q.html", @"x=1&y=2", @"f", @"q.html", @"html"])); S(@"url2", [NSURL URLWithString:@"a b"], nil); NSURLComponents *c = [NSURLComponents componentsWithString:@"http://h/p"]; c.queryItems = @[[NSURLQueryItem queryItemWithName:@"q" value:@"a b"]]; S(@"url3", c.URL.absoluteString, @"http://h/p?q=a%20b"); S(@"furl", [NSURL fileURLWithPath:@"/a b"].absoluteString, @"file:///a%20b"); S(@"furl2", [NSURL fileURLWithPath:@"/a b"].path, @"/a b");
    NSScanner *n = [NSScanner scannerWithString:@"12 abc 3.5 end"]; NSInteger i = 0; double x = 0; NSString *w; ok(@"scan", [n scanInteger:&i] && [n scanUpToString:@" " intoString:&w] && [n scanDouble:&x] && i == 12 && [w isEqual:@"abc"] && x == 3.5 && !n.atEnd); N(@"uuid", [NSUUID UUID].UUIDString.length, 36);
    NSMutableAttributedString *t = [[NSMutableAttributedString alloc] initWithString:@"abcdef" attributes:@{@"k": @1}]; [t addAttribute:@"z" value:@2 range:NSMakeRange(2, 2)]; NSRange g; S(@"attr", [t attributesAtIndex:3 effectiveRange:&g], (@{@"k": @1, @"z": @2})); N(@"attr2", g.location * 10 + g.length, 22); [t replaceCharactersInRange:NSMakeRange(0, 3) withString:@"X"]; S(@"attr3", t.string, @"Xdef"); [t appendAttributedString:[[NSAttributedString alloc] initWithString:@"gh"]]; S(@"attr4", [t attribute:@"k" atIndex:5 effectiveRange:NULL], nil); S(@"attr5", [t attribute:@"z" atIndex:1 effectiveRange:&g], @2);
}
static int by(const void *a, const void *b) { return *(const int *)a - *(const int *)b; }
static jmp_buf place;
static void c_things(void) {
    int v[50]; for (int i = 0; i < 50; i++) v[i] = i * 37 % 50; qsort(v, 50, sizeof *v, by); BOOL r = YES; for (int i = 0; i < 50; i++) if (v[i] != i) r = NO; ok(@"qsort", r); int key = 33; ok(@"bsearch", bsearch(&key, v, 50, 4, by) == v + 33); char b[64]; snprintf(b, 64, "%s|%5d|%-5d|%+.2f|%#x|%c", "ab", 42, 42, 1.5, 255, 'q'); N(@"snprintf", strcmp(b, "ab|   42|42   |+1.50|0xff|q"), 0); int p, q; char w[10]; N(@"sscanf", sscanf("12:34 abc", "%d:%d %s", &p, &q, w), 3); N(@"sscanf2", p * 100 + q, 1234); char t[] = "a,b;c"; char *k = strtok(t, ",;"); int n = 0; while (k) { n++; k = strtok(NULL, ",;"); } N(@"strtok", n, 3); N(@"strtol", strtol("0x1F", NULL, 0), 31); ok(@"math", fabs(sin(1) - 0.8414709848078965) < 1e-15 && fmod(7.5, 2) == 1.5 && round(-2.5) == -3 && powf(2, 10) == 1024 && floorf(-1.5f) == -2);
    volatile int z = 1; if (setjmp(place) == 0) { z = 2; longjmp(place, 7); } else z += 10; N(@"longjmp", z, 12); time_t o = 0; struct tm *m = gmtime(&o); N(@"gmtime", m->tm_year * 100 + m->tm_mday, 7001); strftime(b, 64, "%Y/%m/%d", m); ok(@"ctype", isalpha('a') && !isdigit('a') && toupper('b') == 'B'); char *d = strdup("xyz"); d = realloc(d, 1000); N(@"realloc", strcmp(d, "xyz"), 0); free(d); N(@"strchr", strchr("hello", 'l') - "hello" >= 0 && strrchr("a/b/c", '/')[1] == 'c', 1);
}
static void *worker(void *a) { *(int *)a = 77; return (void *)5; }
static void later(void (^done)(void)) {
    NSMutableArray *l = [NSMutableArray new]; dispatch_async(dispatch_get_global_queue(0, 0), ^{ [l addObject:@"a"]; dispatch_async(dispatch_get_main_queue(), ^{ [l addObject:@"b"]; }); }); [l addObject:@"0"]; dispatch_sync(dispatch_queue_create("q", DISPATCH_QUEUE_SERIAL), ^{ [l addObject:@"s"]; }); static dispatch_once_t once; for (int i = 0; i < 3; i++) dispatch_once(&once, ^{ [l addObject:@"1"]; }); dispatch_semaphore_t s = dispatch_semaphore_create(0); __block int got = 0; dispatch_async(dispatch_get_global_queue(0, 0), ^{ got = 5; dispatch_semaphore_signal(s); }); N(@"sem", dispatch_semaphore_wait(s, DISPATCH_TIME_FOREVER), 0); N(@"sem2", got, 5);
    dispatch_group_t g = dispatch_group_create(); __block int sum = 0; for (int i = 1; i <= 4; i++) dispatch_group_async(g, dispatch_get_global_queue(0, 0), ^{ sum += i; }); dispatch_group_notify(g, dispatch_get_main_queue(), ^{ [l addObject:F(@"g%d", sum)]; }); pthread_t t; int x = 0; void *r; pthread_create(&t, NULL, worker, &x); pthread_join(t, &r); N(@"thread", x + (long)r, 82);
    Dog *d = [Dog new]; NSNotificationCenter *c = [NSNotificationCenter defaultCenter]; [c addObserver:d selector:@selector(noted:) name:@"N" object:nil]; [c postNotificationName:@"N" object:@"o" userInfo:@{@"x": @1}]; [c postNotificationName:@"M" object:nil]; [c removeObserver:d]; [c postNotificationName:@"N" object:nil]; S(@"note", d.seen, @[@"N o 1"]); __block int n = 0; id tok = [c addObserverForName:@"B" object:nil queue:nil usingBlock:^(NSNotification *z) { n++; }]; [c postNotificationName:@"B" object:nil]; [c removeObserver:tok]; [c postNotificationName:@"B" object:nil]; N(@"note2", n, 1);
    Dog *e = [Dog new]; NSTimer *tm = [NSTimer scheduledTimerWithTimeInterval:0.02 target:e selector:@selector(ticked:) userInfo:@"t" repeats:YES]; ok(@"timer", tm.valid); NSOperationQueue *q = [NSOperationQueue new]; NSBlockOperation *o1 = [NSBlockOperation blockOperationWithBlock:^{ [l addObject:@"o1"]; }], *o2 = [NSBlockOperation blockOperationWithBlock:^{ [l addObject:@"o2"]; }]; [o1 addDependency:o2]; [q addOperation:o1]; [q addOperation:o2]; [q waitUntilAllOperationsAreFinished]; ok(@"ops", [l indexOfObject:@"o2"] < [l indexOfObject:@"o1"] && o1.finished); [e performSelector:@selector(description) withObject:nil afterDelay:0.01];
    [[NSURLSession.sharedSession dataTaskWithURL:[NSURL URLWithString:@"http://a.b"] completionHandler:^(NSData *z, id y, NSError *w) { N(@"net", w.code, -1009); }] resume]; dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(0.4 * NSEC_PER_SEC)), dispatch_get_main_queue(), ^{ S(@"order", [l subarrayWithRange:NSMakeRange(0, 3)], (@[@"0", @"s", @"1"])); ok(@"async", [l indexOfObject:@"a"] < [l indexOfObject:@"b"] && [l containsObject:@"g10"]); N(@"ticks", e.seen.count, 3); ok(@"tdone", !tm.valid); done(); });
}
#ifndef NO_MAIN
static volatile int loaded_;
@interface First : NSObject @end
@implementation First
+ (void)load { loaded_ = loaded_ * 10 + 1; }
@end
@interface Next : First @end
@implementation Next
+ (void)load { loaded_ = loaded_ * 10 + 2; }
@end
@interface First (More) @end
@implementation First (More)
+ (void)load { loaded_ = loaded_ * 10 + 3; }
@end
__attribute__((constructor)) static void before(void) { loaded_ = loaded_ * 10 + 4; }
int main(void) {
    @autoreleasepool {
        N(@"what runs before main", loaded_, 1234);
        texts(); lists(); numbers(); dates(); objects(); files(); data(); c_things();
        later(^{ NSLog(@"good %d bad %d", good, bad); });
    }
    return 0;
}
#endif
