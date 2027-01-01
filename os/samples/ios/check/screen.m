// What UIKit does, compared with numbers worked out by hand from the documentation of Apple. The program shows how many answers were right.
#define NO_MAIN
#include "base.m"
#import <UIKit/UIKit.h>

static NSMutableArray *lines;
static void near_(NSString *what, double a, double b) { if (fabs(a - b) < 0.51) good++; else { bad++; NSString *s = F(@"BAD %@: got %g want %g", what, a, b); NSLog(@"%@", s); [lines addObject:s]; } }
static void frame(NSString *what, UIView *v, CGFloat x, CGFloat y, CGFloat w, CGFloat h) {
    CGRect r = v.frame;
    if (fabs(r.origin.x - x) < 0.51 && fabs(r.origin.y - y) < 0.51 && fabs(r.size.width - w) < 0.51 && fabs(r.size.height - h) < 0.51) { good++; return; }
    bad++; NSString *s = F(@"BAD %@: got %@ want {{%g, %g}, {%g, %g}}", what, NSStringFromCGRect(r), x, y, w, h); NSLog(@"%@", s); [lines addObject:s];
}
static UIView *box(UIView *up) { UIView *v = [UIView new]; v.translatesAutoresizingMaskIntoConstraints = NO; [up addSubview:v]; return v; }
#define ON(...) [NSLayoutConstraint activateConstraints:@[__VA_ARGS__]]

@interface Counted : UIView { @public int laid, moved, shown; } @end
@implementation Counted
- (void)layoutSubviews { [super layoutSubviews]; laid++; }
- (void)didMoveToSuperview { moved++; }
- (void)didMoveToWindow { shown++; }
@end

static void views(void) {
    UIView *a = [[UIView alloc] initWithFrame:CGRectMake(10, 20, 200, 100)], *b = [[UIView alloc] initWithFrame:CGRectMake(5, 5, 50, 40)], *c = [[UIView alloc] initWithFrame:CGRectMake(0, 0, 10, 10)];
    [a addSubview:b]; [b addSubview:c];
    CGPoint p = [c convertPoint:CGPointMake(1, 2) toView:a]; near_(@"convertPoint x", p.x, 6); near_(@"convertPoint y", p.y, 7);
    a.center = CGPointMake(0, 0); frame(@"center moves", a, -100, -50, 200, 100);
    b.transform = CGAffineTransformMakeScale(2, 2); frame(@"frame of a scaled view", b, -20, -15, 100, 80); near_(@"its bounds stay", b.bounds.size.width, 50);
    b.transform = CGAffineTransformMakeRotation(M_PI_2); frame(@"frame of a turned view", b, 10, 0, 40, 50); b.transform = CGAffineTransformIdentity;
    b.autoresizingMask = UIViewAutoresizingFlexibleWidth | UIViewAutoresizingFlexibleTopMargin; a.frame = CGRectMake(0, 0, 300, 160); frame(@"flexible width, top", b, 5, 65, 150, 40);
    b.autoresizingMask = UIViewAutoresizingFlexibleLeftMargin | UIViewAutoresizingFlexibleRightMargin; b.frame = CGRectMake(100, 0, 100, 10); a.frame = CGRectMake(0, 0, 400, 160); frame(@"flexible left and right", b, 150, 0, 100, 10);
    [a addSubview:c]; ok(@"moved to another parent", c.superview == a && b.subviews.count == 0 && a.subviews.lastObject == c);
    [a sendSubviewToBack:c]; ok(@"sent to the back", a.subviews.firstObject == c); c.tag = 7; ok(@"viewWithTag", [a viewWithTag:7] == c); ok(@"isDescendant", [c isDescendantOfView:a] && ![a isDescendantOfView:c]);
    ok(@"hitTest", [a hitTest:CGPointMake(160, 5) withEvent:nil] == b); b.userInteractionEnabled = NO; ok(@"hitTest without b", [a hitTest:CGPointMake(160, 5) withEvent:nil] == a); ok(@"hitTest outside", [a hitTest:CGPointMake(-1, 5) withEvent:nil] == nil);
    Counted *n = [[Counted alloc] initWithFrame:CGRectMake(0, 0, 10, 10)]; [a addSubview:n]; [a layoutIfNeeded]; [a layoutIfNeeded]; N(@"layoutSubviews once", n->laid, 1); [n setNeedsLayout]; [n layoutIfNeeded]; N(@"and again", n->laid, 2); [n removeFromSuperview]; N(@"didMoveToSuperview", n->moved, 2);
}
static void constraints(void) {
    UIView *w = [[UIView alloc] initWithFrame:CGRectMake(0, 0, 300, 400)], *a = box(w), *b = box(w), *c = box(w);
    NSLayoutConstraint *h;
    ON([a.leadingAnchor constraintEqualToAnchor:w.leadingAnchor constant:10], [a.topAnchor constraintEqualToAnchor:w.topAnchor constant:20], [a.widthAnchor constraintEqualToAnchor:w.widthAnchor multiplier:0.5 constant:-10], h = [a.heightAnchor constraintEqualToConstant:50],
       [b.leadingAnchor constraintEqualToAnchor:a.trailingAnchor constant:8], [b.trailingAnchor constraintEqualToAnchor:w.trailingAnchor constant:-10], [b.centerYAnchor constraintEqualToAnchor:a.centerYAnchor], [b.heightAnchor constraintEqualToAnchor:a.heightAnchor multiplier:0.4],
       [c.topAnchor constraintEqualToAnchor:a.bottomAnchor constant:10], [c.bottomAnchor constraintEqualToAnchor:w.bottomAnchor], [c.centerXAnchor constraintEqualToAnchor:w.centerXAnchor], [c.widthAnchor constraintEqualToAnchor:c.heightAnchor multiplier:0.25]);
    [w layoutIfNeeded]; frame(@"a", a, 10, 20, 140, 50); frame(@"b", b, 158, 35, 132, 20); frame(@"c", c, 110, 80, 80, 320);
    h.constant = 150; [w layoutIfNeeded]; frame(@"a grown", a, 10, 20, 140, 150); frame(@"c after it", c, 122.5, 180, 55, 220);
    h.active = NO; NSLayoutConstraint *weak_ = [a.heightAnchor constraintEqualToConstant:90]; weak_.priority = 500; ON(weak_, [a.heightAnchor constraintLessThanOrEqualToConstant:60]); [w layoutIfNeeded]; frame(@"the stronger one wins", a, 10, 20, 140, 60);
    w.frame = CGRectMake(0, 0, 200, 400); [w layoutIfNeeded]; frame(@"narrower", a, 10, 20, 90, 60);
    UIView *v = [[UIView alloc] initWithFrame:CGRectMake(0, 0, 320, 100)], *x = box(v), *y = box(v); NSDictionary *d = NSDictionaryOfVariableBindings(x, y);
    [NSLayoutConstraint activateConstraints:[NSLayoutConstraint constraintsWithVisualFormat:@"H:|-20-[x(==y)]-m-[y]-20-|" options:0 metrics:@{@"m": @30} views:d]]; [NSLayoutConstraint activateConstraints:[NSLayoutConstraint constraintsWithVisualFormat:@"V:|[x]|" options:0 metrics:nil views:d]]; [NSLayoutConstraint activateConstraints:[NSLayoutConstraint constraintsWithVisualFormat:@"V:[y(>=30)]-5-|" options:0 metrics:nil views:d]];
    [NSLayoutConstraint constraintWithItem:y attribute:NSLayoutAttributeHeight relatedBy:NSLayoutRelationEqual toItem:x attribute:NSLayoutAttributeHeight multiplier:0.5 constant:0].active = YES;
    [v layoutIfNeeded]; frame(@"format x", x, 20, 0, 125, 100); frame(@"format y", y, 175, 45, 125, 50);
    N(@"constraints of the view", (long)v.constraints.count, 8);
}
static void stacks(void) {
    UIStackView *s = [[UIStackView alloc] initWithFrame:CGRectMake(0, 0, 300, 100)]; NSMutableArray *l = [NSMutableArray new];
    for (int i = 0; i < 3; i++) { UIView *v = [UIView new]; [v.heightAnchor constraintEqualToConstant:20 + i * 10].active = YES; [s addArrangedSubview:v]; [l addObject:v]; }
    s.distribution = UIStackViewDistributionFillEqually; s.spacing = 15; s.alignment = UIStackViewAlignmentCenter; [s layoutIfNeeded];
    frame(@"equal 1", l[0], 0, 40, 90, 20); frame(@"equal 2", l[1], 105, 35, 90, 30); frame(@"equal 3", l[2], 210, 30, 90, 40);
    ((UIView *)l[1]).hidden = YES; [s layoutIfNeeded]; frame(@"without the hidden one", l[2], 157.5, 30, 142.5, 40); ((UIView *)l[1]).hidden = NO;
    s.alignment = UIStackViewAlignmentTrailing; [s layoutIfNeeded]; frame(@"at the bottom", l[0], 0, 80, 90, 20);
    UIStackView *t = [[UIStackView alloc] initWithFrame:CGRectMake(0, 0, 100, 300)]; t.axis = UILayoutConstraintAxisVertical; t.distribution = UIStackViewDistributionEqualSpacing;
    for (int i = 0; i < 3; i++) { UIView *v = [UIView new]; [v.heightAnchor constraintEqualToConstant:40].active = YES; [t addArrangedSubview:v]; l[i] = v; } [t layoutIfNeeded]; frame(@"equal spaces", l[1], 0, 130, 100, 40);
    CGSize z = [t systemLayoutSizeFittingSize:UILayoutFittingCompressedSize]; near_(@"smallest height", z.height, 120);
}
static void lists_(UIWindow *w) {
    UIScrollView *s = [[UIScrollView alloc] initWithFrame:CGRectMake(0, 0, 100, 100)]; s.contentSize = CGSizeMake(100, 500); s.contentInset = UIEdgeInsetsMake(10, 0, 20, 0); [s setContentOffset:CGPointMake(0, 50) animated:NO]; near_(@"offset", s.contentOffset.y, 50); near_(@"bounds follow", s.bounds.origin.y, 50);
    [s scrollRectToVisible:CGRectMake(0, 200, 10, 10) animated:NO]; near_(@"scrollRectToVisible", s.contentOffset.y, 130);
    UICollectionViewFlowLayout *f = [UICollectionViewFlowLayout new]; f.itemSize = CGSizeMake(40, 30); f.sectionInset = UIEdgeInsetsMake(5, 10, 5, 10); f.minimumLineSpacing = 4; f.minimumInteritemSpacing = 6; near_(@"line spacing", f.minimumLineSpacing, 4); near_(@"item size", f.itemSize.width, 40);
}
static void looks(void) {
    CGFloat r, g, b, a; [[UIColor colorWithRed:0.2 green:0.4 blue:0.6 alpha:0.8] getRed:&r green:&g blue:&b alpha:&a]; ok(@"color", fabs(r - 0.2) < 0.01 && fabs(g - 0.4) < 0.01 && fabs(b - 0.6) < 0.01 && fabs(a - 0.8) < 0.01); ok(@"equal colors", [[UIColor redColor] isEqual:[UIColor colorWithRed:1 green:0 blue:0 alpha:1]]);
    UIGraphicsBeginImageContextWithOptions(CGSizeMake(20, 10), NO, 2); [[UIColor blueColor] setFill]; UIRectFill(CGRectMake(0, 0, 20, 10)); UIImage *i = UIGraphicsGetImageFromCurrentImageContext(); UIGraphicsEndImageContext(); near_(@"picture", i.size.width, 20); near_(@"its scale", i.scale, 2);
    UIImage *j = [UIImage imageWithData:UIImagePNGRepresentation(i)]; near_(@"read back", j.size.width, 40);
    UIBezierPath *p = [UIBezierPath bezierPathWithOvalInRect:CGRectMake(0, 0, 40, 20)]; ok(@"containsPoint", [p containsPoint:CGPointMake(20, 10)] && ![p containsPoint:CGPointMake(1, 1)]);
    UILabel *l = [UILabel new]; l.text = @"abc"; [l sizeToFit]; ok(@"sizeToFit", l.bounds.size.width > 10 && l.bounds.size.height > 15); l.numberOfLines = 0; l.text = @"a\nb\nc"; CGFloat h = l.bounds.size.height; [l sizeToFit]; ok(@"three lines", fabs(l.bounds.size.height - 3 * h) < 3);
    UISlider *s = [UISlider new]; s.maximumValue = 10; s.value = 25; near_(@"slider stays inside", s.value, 10); UIStepper *q = [UIStepper new]; q.value = 200; near_(@"stepper too", q.value, 100);
}
@interface Shown : UIViewController @property (nonatomic, strong) NSMutableArray *seen; @end
@implementation Shown
- (void)viewDidLoad { [super viewDidLoad]; [_seen addObject:@"load"]; self.view.backgroundColor = [UIColor systemBackgroundColor]; }
- (void)viewWillAppear:(BOOL)a { [super viewWillAppear:a]; [_seen addObject:@"will"]; } - (void)viewDidAppear:(BOOL)a { [super viewDidAppear:a]; [_seen addObject:@"did"]; }
- (void)viewWillDisappear:(BOOL)a { [super viewWillDisappear:a]; [_seen addObject:@"-will"]; } - (void)viewDidDisappear:(BOOL)a { [super viewDidDisappear:a]; [_seen addObject:@"-did"]; }
@end

@interface App : UIResponder <UIApplicationDelegate, UITextFieldDelegate> @property (nonatomic, strong) UIWindow *window; @end
@implementation App { UILabel *_big; UITextView *_more; NSMutableArray *_a, *_b; UINavigationController *_nav; }
- (Shown *)make:(NSMutableArray *)l { Shown *s = [Shown new]; s.seen = l; return s; }
- (BOOL)application:(UIApplication *)a didFinishLaunchingWithOptions:(NSDictionary *)o {
    lines = [NSMutableArray new]; _a = [NSMutableArray new]; _b = [NSMutableArray new];
    _window = [[UIWindow alloc] initWithFrame:[UIScreen mainScreen].bounds];
    Shown *s = [self make:_a]; s.title = @"iOS тексеру"; _nav = [[UINavigationController alloc] initWithRootViewController:s]; _window.rootViewController = _nav; [_window makeKeyAndVisible];
    _big = [[UILabel alloc] initWithFrame:CGRectMake(0, 90, _window.bounds.size.width, 60)]; _big.font = [UIFont boldSystemFontOfSize:26]; _big.textAlignment = NSTextAlignmentCenter; _big.text = @"..."; [s.view addSubview:_big];
    _more = [[UITextView alloc] initWithFrame:CGRectMake(16, 160, _window.bounds.size.width - 32, 400)]; _more.editable = NO; _more.font = [UIFont systemFontOfSize:13]; [s.view addSubview:_more];
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC / 10), dispatch_get_main_queue(), ^{ [self first]; });
    return YES;
}
- (void)first {
    S(@"the first screen", _a, (@[@"load", @"will", @"did"]));
    texts(); lists(); numbers(); dates(); objects(); files(); data(); c_things(); views(); constraints(); stacks(); lists_(_window); looks();
    [_nav pushViewController:[self make:_b] animated:YES];
    later(^{ [self second]; });
}
- (void)second {
    S(@"pushed over", _a, (@[@"load", @"will", @"did", @"-will", @"-did"])); S(@"the new one", _b, (@[@"load", @"will", @"did"])); N(@"two controllers", (long)_nav.viewControllers.count, 2);
    [_nav popViewControllerAnimated:YES]; __weak UIViewController *w = _nav.topViewController; ok(@"top", w == _nav.viewControllers[0]);
    __block BOOL ended = NO; UIView *v = [[UIView alloc] initWithFrame:CGRectMake(0, 0, 10, 10)]; [_nav.topViewController.view addSubview:v];
    [UIView animateWithDuration:0.2 animations:^{ v.alpha = 0; v.frame = CGRectMake(50, 50, 10, 10); } completion:^(BOOL f) { ended = f; [v removeFromSuperview]; }]; frame(@"animated: the end is known at once", v, 50, 50, 10, 10);
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC * 7 / 10), dispatch_get_main_queue(), ^{
        ok(@"animation ended", ended && v.superview == nil); S(@"back again", self->_a, (@[@"load", @"will", @"did", @"-will", @"-did", @"will", @"did"])); S(@"the other is gone", self->_b, (@[@"load", @"will", @"did", @"-will", @"-did"]));
        NSLog(@"good %d bad %d", good, bad); self->_big.text = F(@"%d дұрыс, %d қате", good, bad); self->_big.textColor = bad ? [UIColor systemRedColor] : [UIColor systemGreenColor];
        self->_more.text = bad ? [lines componentsJoinedByString:@"\n"] : @"Foundation мен UIKit функцияларының жауаптары Apple құжаттамасындағымен салыстырылды.";
    });
}
@end
int main(int argc, char *argv[]) { @autoreleasepool { return UIApplicationMain(argc, argv, nil, NSStringFromClass([App class])); } }
