// 2048 for iOS: slide the tiles with the finger, the mouse or the arrow keys; equal ones become one. The best result is kept.
#import <UIKit/UIKit.h>
#import <QuartzCore/QuartzCore.h>

@interface Tile : UILabel
@property (nonatomic) int number;
@end
@implementation Tile
- (void)setNumber:(int)n {
    _number = n;
    static const int colors[] = {0xEEE4DA, 0xEDE0C8, 0xF2B179, 0xF59563, 0xF67C5F, 0xF65E3B, 0xEDCF72, 0xEDCC61, 0xEDC850, 0xEDC53F, 0xEDC22E};
    int i = 0; while (1 << (i + 1) < n && i < 10) i++;
    int c = colors[i];
    self.backgroundColor = [UIColor colorWithRed:(c >> 16) / 255.0 green:(c >> 8 & 255) / 255.0 blue:(c & 255) / 255.0 alpha:1];
    self.textColor = n < 8 ? [UIColor colorWithWhite:0.4 alpha:1] : [UIColor whiteColor];
    self.text = [NSString stringWithFormat:@"%d", n];
    self.font = [UIFont boldSystemFontOfSize:n < 100 ? 34 : n < 1000 ? 28 : 22];
}
@end

@interface Game : UIViewController
@end
@implementation Game {
    UIView *_board; Tile *_tiles[4][4]; UILabel *_score, *_best; int _points, _top; CGFloat _size; BOOL _over;
}
- (UILabel *)box:(NSString *)title at:(CGFloat)x {
    UIView *v = [[UIView alloc] initWithFrame:CGRectMake(x, 40, 90, 56)]; v.backgroundColor = [UIColor colorWithRed:0.73 green:0.68 blue:0.63 alpha:1]; v.layer.cornerRadius = 6;
    UILabel *a = [[UILabel alloc] initWithFrame:CGRectMake(0, 6, 90, 16)]; a.text = title; a.textAlignment = NSTextAlignmentCenter; a.font = [UIFont boldSystemFontOfSize:11]; a.textColor = [UIColor colorWithWhite:0.95 alpha:1];
    UILabel *b = [[UILabel alloc] initWithFrame:CGRectMake(0, 22, 90, 28)]; b.textAlignment = NSTextAlignmentCenter; b.font = [UIFont boldSystemFontOfSize:22]; b.textColor = [UIColor whiteColor];
    [v addSubview:a]; [v addSubview:b]; [self.view addSubview:v];
    return b;
}
- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor = [UIColor colorWithRed:0.98 green:0.97 blue:0.94 alpha:1];
    UILabel *t = [[UILabel alloc] initWithFrame:CGRectMake(20, 40, 130, 56)]; t.text = @"2048"; t.font = [UIFont boldSystemFontOfSize:46]; t.textColor = [UIColor colorWithRed:0.47 green:0.43 blue:0.4 alpha:1]; [self.view addSubview:t];
    _score = [self box:@"ҰПАЙ" at:165]; _best = [self box:@"ҮЗДІК" at:265];
    _top = (int)[[NSUserDefaults standardUserDefaults] integerForKey:@"best"];
    UILabel *s = [[UILabel alloc] initWithFrame:CGRectMake(20, 110, 200, 40)]; s.text = @"Бірдей сандарды қосып,\n2048-ге жетіңіз"; s.numberOfLines = 2; s.font = [UIFont systemFontOfSize:14]; s.textColor = [UIColor grayColor]; [self.view addSubview:s];
    UIButton *b = [UIButton buttonWithType:UIButtonTypeSystem]; b.frame = CGRectMake(235, 110, 120, 38); [b setTitle:@"Жаңа ойын" forState:UIControlStateNormal]; [b setTitleColor:[UIColor whiteColor] forState:UIControlStateNormal]; b.titleLabel.font = [UIFont boldSystemFontOfSize:15];
    b.backgroundColor = [UIColor colorWithRed:0.56 green:0.48 blue:0.4 alpha:1]; b.layer.cornerRadius = 6; [b addTarget:self action:@selector(begin) forControlEvents:UIControlEventTouchUpInside]; [self.view addSubview:b];
    _board = [[UIView alloc] initWithFrame:CGRectMake(20, 170, 335, 335)]; _board.backgroundColor = [UIColor colorWithRed:0.73 green:0.68 blue:0.63 alpha:1]; _board.layer.cornerRadius = 8; [self.view addSubview:_board];
    _size = (335 - 5 * 11) / 4.0;
    for (int y = 0; y < 4; y++) for (int x = 0; x < 4; x++) { UIView *v = [[UIView alloc] initWithFrame:[self placeX:x y:y]]; v.backgroundColor = [UIColor colorWithRed:0.8 green:0.75 blue:0.71 alpha:1]; v.layer.cornerRadius = 5; [_board addSubview:v]; }
    for (int i = 0; i < 4; i++) { UISwipeGestureRecognizer *g = [[UISwipeGestureRecognizer alloc] initWithTarget:self action:@selector(swiped:)]; g.direction = 1 << i; [self.view addGestureRecognizer:g]; }
    [self begin];
}
- (CGRect)placeX:(int)x y:(int)y { return CGRectMake(11 + x * (_size + 11), 11 + y * (_size + 11), _size, _size); }
- (void)begin {
    for (int y = 0; y < 4; y++) for (int x = 0; x < 4; x++) { [_tiles[y][x] removeFromSuperview]; _tiles[y][x] = nil; }
    _points = 0; _over = NO; [self add]; [self add]; [self show];
}
- (void)show {
    if (_points > _top) { _top = _points; [[NSUserDefaults standardUserDefaults] setInteger:_top forKey:@"best"]; }
    _score.text = [NSString stringWithFormat:@"%d", _points]; _best.text = [NSString stringWithFormat:@"%d", _top];
}
- (void)add {
    int free = 0; for (int i = 0; i < 16; i++) if (!_tiles[i / 4][i % 4]) free++;
    if (!free) return;
    int n = arc4random_uniform(free);
    for (int i = 0; i < 16; i++) {
        if (_tiles[i / 4][i % 4] || n--) continue;
        Tile *t = [[Tile alloc] initWithFrame:[self placeX:i % 4 y:i / 4]]; t.textAlignment = NSTextAlignmentCenter; t.layer.cornerRadius = 5; t.clipsToBounds = YES; t.number = arc4random_uniform(10) ? 2 : 4;
        [_board addSubview:t]; _tiles[i / 4][i % 4] = t;
        t.transform = CGAffineTransformMakeScale(0.1, 0.1);
        [UIView animateWithDuration:0.18 animations:^{ t.transform = CGAffineTransformIdentity; }];
        return;
    }
}
- (void)swiped:(UISwipeGestureRecognizer *)g { [self moveX:g.direction == 1 ? 1 : g.direction == 2 ? -1 : 0 y:g.direction == 8 ? 1 : g.direction == 4 ? -1 : 0]; }
- (void)moveX:(int)dx y:(int)dy {
    if (_over) return;
    BOOL moved = NO; NSMutableArray *gone = [NSMutableArray new], *grown = [NSMutableArray new]; BOOL joined[4][4] = {{0}};
    for (int i = 0; i < 4; i++) for (int j = 0; j < 4; j++) {
        int x = dx > 0 ? 3 - j : dx < 0 ? j : i, y = dy > 0 ? 3 - j : dy < 0 ? j : i;
        Tile *t = _tiles[y][x]; if (!t) continue;
        int a = x, b = y;
        while (a + dx >= 0 && a + dx < 4 && b + dy >= 0 && b + dy < 4) {
            Tile *o = _tiles[b + dy][a + dx];
            if (o && (o.number != t.number || joined[b + dy][a + dx])) break;
            a += dx; b += dy;
            if (o) { joined[b][a] = YES; [gone addObject:o]; [grown addObject:t]; break; }
        }
        if (a == x && b == y) continue;
        moved = YES; _tiles[y][x] = nil; _tiles[b][a] = t; [_board bringSubviewToFront:t];
        [UIView animateWithDuration:0.12 animations:^{ t.frame = [self placeX:a y:b]; }];
    }
    if (!moved) return;
    for (Tile *t in grown) { t.number *= 2; _points += t.number; }
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(0.12 * NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
        for (Tile *t in gone) [t removeFromSuperview];
        for (Tile *t in grown) { CABasicAnimation *a = [CABasicAnimation animationWithKeyPath:@"transform.scale"]; a.fromValue = @1; a.toValue = @1.15; a.duration = 0.08; a.autoreverses = YES; [t.layer addAnimation:a forKey:@"grow"]; }
        [self add]; [self show];
        if (![self canMove]) [self end];
    });
}
- (BOOL)canMove {
    for (int y = 0; y < 4; y++) for (int x = 0; x < 4; x++) {
        if (!_tiles[y][x]) return YES;
        if (x < 3 && _tiles[y][x + 1].number == _tiles[y][x].number) return YES;
        if (y < 3 && _tiles[y + 1][x].number == _tiles[y][x].number) return YES;
    }
    return NO;
}
- (void)end {
    _over = YES;
    UIAlertController *a = [UIAlertController alertControllerWithTitle:@"Ойын бітті" message:[NSString stringWithFormat:@"Жинаған ұпайыңыз: %d", _points] preferredStyle:UIAlertControllerStyleAlert];
    [a addAction:[UIAlertAction actionWithTitle:@"Қайта ойнау" style:UIAlertActionStyleDefault handler:^(UIAlertAction *x) { [self begin]; }]];
    [self presentViewController:a animated:YES completion:nil];
}
- (BOOL)canBecomeFirstResponder { return YES; }
- (void)viewDidAppear:(BOOL)a { [super viewDidAppear:a]; [self becomeFirstResponder]; }
- (NSArray *)keyCommands {
    NSMutableArray *l = [NSMutableArray new];
    for (NSString *s in @[UIKeyInputUpArrow, UIKeyInputDownArrow, UIKeyInputLeftArrow, UIKeyInputRightArrow]) [l addObject:[UIKeyCommand keyCommandWithInput:s modifierFlags:0 action:@selector(key:)]];
    return l;
}
- (void)key:(UIKeyCommand *)k {
    if (k.input == UIKeyInputUpArrow) [self moveX:0 y:-1]; else if (k.input == UIKeyInputDownArrow) [self moveX:0 y:1]; else [self moveX:k.input == UIKeyInputLeftArrow ? -1 : 1 y:0];
}
@end

@interface App : UIResponder <UIApplicationDelegate>
@property (nonatomic, strong) UIWindow *window;
@end
@implementation App
- (BOOL)application:(UIApplication *)a didFinishLaunchingWithOptions:(NSDictionary *)o {
    _window = [[UIWindow alloc] initWithFrame:[UIScreen mainScreen].bounds]; _window.rootViewController = [Game new]; [_window makeKeyAndVisible];
    return YES;
}
@end
int main(int argc, char *argv[]) {
    @autoreleasepool { return UIApplicationMain(argc, argv, nil, NSStringFromClass([App class])); }
}
