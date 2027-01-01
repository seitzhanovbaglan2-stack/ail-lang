// A list of tasks for iOS: what is written stays, a row can be ticked, moved and deleted. Written with UIKit and nothing else.
#import <UIKit/UIKit.h>

@interface Task : NSObject <NSCoding>
@property (nonatomic, copy) NSString *name, *more;
@property (nonatomic) BOOL done, star;
@end
@implementation Task
- (instancetype)initWithCoder:(NSCoder *)c {
    if ((self = [super init])) { _name = [c decodeObjectForKey:@"name"]; _more = [c decodeObjectForKey:@"more"]; _done = [c decodeBoolForKey:@"done"]; _star = [c decodeBoolForKey:@"star"]; }
    return self;
}
- (void)encodeWithCoder:(NSCoder *)c { [c encodeObject:_name forKey:@"name"]; [c encodeObject:_more forKey:@"more"]; [c encodeBool:_done forKey:@"done"]; [c encodeBool:_star forKey:@"star"]; }
@end

// One task: its name, a note and a switch.
@interface TaskScreen : UIViewController <UITextFieldDelegate>
@property (nonatomic, strong) Task *task;
@property (nonatomic, copy) void (^changed)(void);
@end
@implementation TaskScreen {
    UITextField *_name; UITextView *_more; UISwitch *_star;
}
- (void)viewDidLoad {
    [super viewDidLoad];
    self.title = @"Тапсырма";
    self.view.backgroundColor = [UIColor systemGroupedBackgroundColor];
    _name = [UITextField new]; _name.text = _task.name; _name.borderStyle = UITextBorderStyleRoundedRect; _name.placeholder = @"Атауы"; _name.delegate = self;
    _more = [UITextView new]; _more.text = _task.more; _more.font = [UIFont systemFontOfSize:16]; _more.layer.cornerRadius = 8; _more.backgroundColor = [UIColor secondarySystemGroupedBackgroundColor];
    _star = [UISwitch new]; _star.on = _task.star;
    UILabel *say = [UILabel new]; say.text = @"Маңызды";
    UIStackView *row = [[UIStackView alloc] initWithArrangedSubviews:@[say, _star]]; row.alignment = UIStackViewAlignmentCenter;
    UILabel *note = [UILabel new]; note.text = @"ЕСКЕРТПЕ"; note.font = [UIFont systemFontOfSize:13]; note.textColor = [UIColor secondaryLabelColor];
    UIStackView *all = [[UIStackView alloc] initWithArrangedSubviews:@[_name, row, note, _more]];
    all.axis = UILayoutConstraintAxisVertical; all.spacing = 14; all.translatesAutoresizingMaskIntoConstraints = NO;
    [self.view addSubview:all];
    UILayoutGuide *g = self.view.safeAreaLayoutGuide;
    [NSLayoutConstraint activateConstraints:@[[all.topAnchor constraintEqualToAnchor:g.topAnchor constant:20], [all.leadingAnchor constraintEqualToAnchor:g.leadingAnchor constant:16],
        [all.trailingAnchor constraintEqualToAnchor:g.trailingAnchor constant:-16], [_more.heightAnchor constraintEqualToConstant:180]]];
}
- (BOOL)textFieldShouldReturn:(UITextField *)f { [f resignFirstResponder]; return YES; }
- (void)viewWillDisappear:(BOOL)a {
    [super viewWillDisappear:a];
    if (_name.text.length) _task.name = _name.text;
    _task.more = _more.text; _task.star = _star.on;
    if (_changed) _changed();
}
@end

@interface List : UITableViewController
@end
@implementation List {
    NSMutableArray<Task *> *_tasks;
}
- (NSString *)path { return [NSSearchPathForDirectoriesInDomains(NSDocumentDirectory, NSUserDomainMask, YES).firstObject stringByAppendingPathComponent:@"tasks.data"]; }
- (void)save { [NSKeyedArchiver archiveRootObject:_tasks toFile:[self path]]; }
- (void)viewDidLoad {
    [super viewDidLoad];
    self.title = @"Тапсырмалар";
    self.navigationController.navigationBar.prefersLargeTitles = YES;
    self.navigationItem.leftBarButtonItem = self.editButtonItem;
    self.navigationItem.rightBarButtonItem = [[UIBarButtonItem alloc] initWithBarButtonSystemItem:UIBarButtonSystemItemAdd target:self action:@selector(add)];
    _tasks = [[NSKeyedUnarchiver unarchiveObjectWithFile:[self path]] mutableCopy];
    if (!_tasks) {
        _tasks = [NSMutableArray new];
        for (NSString *s in @[@"Нан мен сүт алу", @"Анаға қоңырау шалу", @"AIL тілінде бағдарлама жазу"]) { Task *t = [Task new]; t.name = s; [_tasks addObject:t]; }
        _tasks[2].star = YES; _tasks[2].more = @"Бұл бағдарлама iPhone-ға жазылған, бірақ «Шаңырақ» жүйесінде істеп тұр.";
    }
}
- (void)add {
    UIAlertController *a = [UIAlertController alertControllerWithTitle:@"Жаңа тапсырма" message:nil preferredStyle:UIAlertControllerStyleAlert];
    [a addTextFieldWithConfigurationHandler:^(UITextField *f) { f.placeholder = @"Не істеу керек?"; }];
    [a addAction:[UIAlertAction actionWithTitle:@"Болдырмау" style:UIAlertActionStyleCancel handler:nil]];
    __weak UIAlertController *w = a;
    [a addAction:[UIAlertAction actionWithTitle:@"Қосу" style:UIAlertActionStyleDefault handler:^(UIAlertAction *x) {
        NSString *s = [w.textFields[0].text stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceCharacterSet]];
        if (!s.length) return;
        Task *t = [Task new]; t.name = s;
        [self->_tasks insertObject:t atIndex:0];
        [self.tableView insertRowsAtIndexPaths:@[[NSIndexPath indexPathForRow:0 inSection:0]] withRowAnimation:UITableViewRowAnimationAutomatic];
        [self save];
    }]];
    [self presentViewController:a animated:YES completion:nil];
}
- (NSInteger)tableView:(UITableView *)v numberOfRowsInSection:(NSInteger)s { return _tasks.count; }
- (UITableViewCell *)tableView:(UITableView *)v cellForRowAtIndexPath:(NSIndexPath *)p {
    UITableViewCell *c = [v dequeueReusableCellWithIdentifier:@"task"];
    if (!c) {
        c = [[UITableViewCell alloc] initWithStyle:UITableViewCellStyleSubtitle reuseIdentifier:@"task"];
        c.accessoryType = UITableViewCellAccessoryDisclosureIndicator;
        c.imageView.userInteractionEnabled = YES;
        [c.imageView addGestureRecognizer:[[UITapGestureRecognizer alloc] initWithTarget:self action:@selector(tick:)]];
    }
    Task *t = _tasks[p.row];
    c.imageView.image = [UIImage systemImageNamed:t.done ? @"checkmark.circle.fill" : @"circle"];
    c.textLabel.attributedText = [[NSAttributedString alloc] initWithString:t.name attributes:t.done ? @{NSStrikethroughStyleAttributeName: @1, NSForegroundColorAttributeName: [UIColor secondaryLabelColor]} : @{NSFontAttributeName: t.star ? [UIFont boldSystemFontOfSize:17] : [UIFont systemFontOfSize:17]}];
    c.detailTextLabel.text = t.more; c.detailTextLabel.textColor = [UIColor secondaryLabelColor];
    return c;
}
- (void)tick:(UITapGestureRecognizer *)g {
    NSIndexPath *p = [self.tableView indexPathForRowAtPoint:[g locationInView:self.tableView]];
    if (!p) return;
    _tasks[p.row].done = !_tasks[p.row].done;
    [self.tableView reloadRowsAtIndexPaths:@[p] withRowAnimation:UITableViewRowAnimationFade];
    [self save];
}
- (void)tableView:(UITableView *)v didSelectRowAtIndexPath:(NSIndexPath *)p {
    TaskScreen *s = [TaskScreen new]; s.task = _tasks[p.row];
    s.changed = ^{ [self.tableView reloadData]; [self save]; };
    [self.navigationController pushViewController:s animated:YES];
}
- (void)tableView:(UITableView *)v commitEditingStyle:(UITableViewCellEditingStyle)e forRowAtIndexPath:(NSIndexPath *)p {
    [_tasks removeObjectAtIndex:p.row];
    [v deleteRowsAtIndexPaths:@[p] withRowAnimation:UITableViewRowAnimationFade];
    [self save];
}
- (void)tableView:(UITableView *)v moveRowAtIndexPath:(NSIndexPath *)a toIndexPath:(NSIndexPath *)b {
    Task *t = _tasks[a.row]; [_tasks removeObjectAtIndex:a.row]; [_tasks insertObject:t atIndex:b.row];
    [self save];
}
@end

@interface App : UIResponder <UIApplicationDelegate>
@property (nonatomic, strong) UIWindow *window;
@end
@implementation App
- (BOOL)application:(UIApplication *)a didFinishLaunchingWithOptions:(NSDictionary *)o {
    _window = [[UIWindow alloc] initWithFrame:[UIScreen mainScreen].bounds];
    _window.rootViewController = [[UINavigationController alloc] initWithRootViewController:[[List alloc] initWithStyle:UITableViewStylePlain]];
    [_window makeKeyAndVisible];
    return YES;
}
@end
int main(int argc, char *argv[]) {
    @autoreleasepool { return UIApplicationMain(argc, argv, nil, NSStringFromClass([App class])); }
}
