// The part of UIKit that the sample programs use, written for this project: names and numbers are those of the system.
#pragma once
#include "../Foundation/Foundation.h"
#include "../QuartzCore/QuartzCore.h"
typedef struct { CGFloat top, left, bottom, right; } UIEdgeInsets; typedef struct { CGFloat horizontal, vertical; } UIOffset; EXT const UIEdgeInsets UIEdgeInsetsZero; static inline UIEdgeInsets UIEdgeInsetsMake(CGFloat a, CGFloat b, CGFloat c, CGFloat d) { UIEdgeInsets r; r.top = a; r.left = b; r.bottom = c; r.right = d; return r; }
static inline CGRect UIEdgeInsetsInsetRect(CGRect r, UIEdgeInsets e) { r.origin.x += e.left; r.origin.y += e.top; r.size.width -= e.left + e.right; r.size.height -= e.top + e.bottom; return r; }
EXT NSString *NSStringFromCGRect(CGRect), *NSStringFromCGPoint(CGPoint), *NSStringFromCGSize(CGSize); EXT CGContextRef UIGraphicsGetCurrentContext(void); EXT void UIGraphicsBeginImageContext(CGSize), UIGraphicsBeginImageContextWithOptions(CGSize, BOOL, CGFloat), UIGraphicsEndImageContext(void), UIRectFill(CGRect);
EXT int UIApplicationMain(int, char *[], NSString *, NSString *);
@class UIView, UIColor, UIFont, UIImage, UIWindow, UIViewController, UINavigationController, UITabBarController, UITableView, UITableViewCell, UIEvent, UITouch, UIGestureRecognizer, UIBarButtonItem, UINavigationItem, UITabBarItem, UIScene, UISceneSession, UISceneConnectionOptions, UIWindowScene, NSLayoutConstraint, NSLayoutXAxisAnchor, NSLayoutYAxisAnchor, NSLayoutDimension, UILayoutGuide, UITraitCollection, UICollectionView, UICollectionViewLayout, UIApplication, UIControl, UIAction, UIBezierPath, UIScreen, UIRefreshControl, UISearchController, UIToolbar, UITextField, UITextView, UIScrollView, UISearchBar, UIPickerView;
EXT UIImage *UIGraphicsGetImageFromCurrentImageContext(void); EXT NSData *UIImagePNGRepresentation(UIImage *);
EXT NSString *const NSFontAttributeName, *const NSForegroundColorAttributeName, *const NSBackgroundColorAttributeName, *const NSUnderlineStyleAttributeName, *const NSStrikethroughStyleAttributeName, *const NSParagraphStyleAttributeName, *const NSKernAttributeName, *const UIApplicationDidBecomeActiveNotification, *const UIApplicationWillResignActiveNotification, *const UIApplicationDidEnterBackgroundNotification, *const UITextFieldTextDidChangeNotification, *const UIKeyboardWillShowNotification, *const UICollectionElementKindSectionHeader;
typedef NS_ENUM(NSInteger, NSTextAlignment) { NSTextAlignmentLeft, NSTextAlignmentCenter, NSTextAlignmentRight, NSTextAlignmentJustified, NSTextAlignmentNatural };
typedef NS_ENUM(NSInteger, NSLineBreakMode) { NSLineBreakByWordWrapping, NSLineBreakByCharWrapping, NSLineBreakByClipping, NSLineBreakByTruncatingHead, NSLineBreakByTruncatingTail, NSLineBreakByTruncatingMiddle };
typedef NS_OPTIONS(NSUInteger, UIViewAutoresizing) { UIViewAutoresizingNone, UIViewAutoresizingFlexibleLeftMargin = 1, UIViewAutoresizingFlexibleWidth = 2, UIViewAutoresizingFlexibleRightMargin = 4, UIViewAutoresizingFlexibleTopMargin = 8, UIViewAutoresizingFlexibleHeight = 16, UIViewAutoresizingFlexibleBottomMargin = 32 };
typedef NS_ENUM(NSInteger, UIViewContentMode) { UIViewContentModeScaleToFill, UIViewContentModeScaleAspectFit, UIViewContentModeScaleAspectFill, UIViewContentModeRedraw, UIViewContentModeCenter, UIViewContentModeTop, UIViewContentModeBottom, UIViewContentModeLeft, UIViewContentModeRight };
typedef NS_OPTIONS(NSUInteger, UIViewAnimationOptions) { UIViewAnimationOptionAllowUserInteraction = 2, UIViewAnimationOptionBeginFromCurrentState = 4, UIViewAnimationOptionRepeat = 8, UIViewAnimationOptionAutoreverse = 16, UIViewAnimationOptionCurveEaseInOut = 0, UIViewAnimationOptionCurveEaseIn = 1 << 16, UIViewAnimationOptionCurveEaseOut = 2 << 16, UIViewAnimationOptionCurveLinear = 3 << 16, UIViewAnimationOptionTransitionCrossDissolve = 5 << 20 };
typedef NS_OPTIONS(NSUInteger, UIControlEvents) { UIControlEventTouchDown = 1, UIControlEventTouchUpInside = 64, UIControlEventTouchUpOutside = 128, UIControlEventValueChanged = 4096, UIControlEventPrimaryActionTriggered = 8192, UIControlEventEditingDidBegin = 65536, UIControlEventEditingChanged = 131072, UIControlEventEditingDidEnd = 262144, UIControlEventEditingDidEndOnExit = 524288 };
typedef NS_OPTIONS(NSUInteger, UIControlState) { UIControlStateNormal, UIControlStateHighlighted = 1, UIControlStateDisabled = 2, UIControlStateSelected = 4 };
typedef float UILayoutPriority; static const UILayoutPriority UILayoutPriorityRequired = 1000, UILayoutPriorityDefaultHigh = 750, UILayoutPriorityDefaultLow = 250;
typedef NS_ENUM(NSInteger, UILayoutConstraintAxis) { UILayoutConstraintAxisHorizontal, UILayoutConstraintAxisVertical };
typedef NS_ENUM(NSInteger, NSLayoutRelation) { NSLayoutRelationLessThanOrEqual = -1, NSLayoutRelationEqual, NSLayoutRelationGreaterThanOrEqual };
typedef NS_ENUM(NSInteger, NSLayoutAttribute) { NSLayoutAttributeLeft = 1, NSLayoutAttributeRight, NSLayoutAttributeTop, NSLayoutAttributeBottom, NSLayoutAttributeLeading, NSLayoutAttributeTrailing, NSLayoutAttributeWidth, NSLayoutAttributeHeight, NSLayoutAttributeCenterX, NSLayoutAttributeCenterY, NSLayoutAttributeLastBaseline, NSLayoutAttributeFirstBaseline, NSLayoutAttributeNotAnAttribute = 0 };
typedef CGFloat UIFontWeight; EXT const UIFontWeight UIFontWeightLight, UIFontWeightRegular, UIFontWeightMedium, UIFontWeightSemibold, UIFontWeightBold, UIFontWeightHeavy; EXT NSString *const UIFontTextStyleBody, *const UIFontTextStyleHeadline, *const UIFontTextStyleTitle1, *const UIFontTextStyleCaption1;
EXT const CGFloat UITableViewAutomaticDimension; EXT const CGSize UILayoutFittingCompressedSize;
@interface UIColor : NSObject
+ (UIColor *)colorWithRed:(CGFloat)r green:(CGFloat)g blue:(CGFloat)b alpha:(CGFloat)a; + (UIColor *)colorWithWhite:(CGFloat)w alpha:(CGFloat)a; + (UIColor *)colorWithHue:(CGFloat)h saturation:(CGFloat)s brightness:(CGFloat)b alpha:(CGFloat)a; + (UIColor *)colorWithPatternImage:(UIImage *)i; - (UIColor *)colorWithAlphaComponent:(CGFloat)a; - (BOOL)getRed:(CGFloat *)r green:(CGFloat *)g blue:(CGFloat *)b alpha:(CGFloat *)a; - (void)set; - (void)setFill; - (void)setStroke; @property(readonly) CGColorRef CGColor;
+ (UIColor *)blackColor; + (UIColor *)whiteColor; + (UIColor *)clearColor; + (UIColor *)redColor; + (UIColor *)greenColor; + (UIColor *)blueColor; + (UIColor *)yellowColor; + (UIColor *)orangeColor; + (UIColor *)purpleColor; + (UIColor *)grayColor; + (UIColor *)lightGrayColor; + (UIColor *)darkGrayColor; + (UIColor *)cyanColor; + (UIColor *)magentaColor; + (UIColor *)brownColor;
+ (UIColor *)systemRedColor; + (UIColor *)systemGreenColor; + (UIColor *)systemBlueColor; + (UIColor *)systemOrangeColor; + (UIColor *)systemYellowColor; + (UIColor *)systemPurpleColor; + (UIColor *)systemPinkColor; + (UIColor *)systemTealColor; + (UIColor *)systemIndigoColor; + (UIColor *)systemGrayColor; + (UIColor *)systemGray5Color; + (UIColor *)systemGray6Color; + (UIColor *)labelColor; + (UIColor *)secondaryLabelColor; + (UIColor *)systemBackgroundColor; + (UIColor *)secondarySystemBackgroundColor; + (UIColor *)systemGroupedBackgroundColor; + (UIColor *)secondarySystemGroupedBackgroundColor; + (UIColor *)separatorColor;
@end
@interface UIFont : NSObject
+ (UIFont *)systemFontOfSize:(CGFloat)s; + (UIFont *)boldSystemFontOfSize:(CGFloat)s; + (UIFont *)italicSystemFontOfSize:(CGFloat)s; + (UIFont *)systemFontOfSize:(CGFloat)s weight:(UIFontWeight)w; + (UIFont *)monospacedDigitSystemFontOfSize:(CGFloat)s weight:(UIFontWeight)w; + (UIFont *)fontWithName:(NSString *)n size:(CGFloat)s; + (UIFont *)preferredFontForTextStyle:(NSString *)s; @property(readonly) CGFloat pointSize, lineHeight, ascender; @property(readonly) NSString *fontName;
@end
@interface UIImage : NSObject <NSCopying>
+ (UIImage *)imageNamed:(NSString *)n; + (UIImage *)systemImageNamed:(NSString *)n; + (UIImage *)imageWithData:(NSData *)d; + (UIImage *)imageWithContentsOfFile:(NSString *)p; @property(readonly) CGSize size; @property(readonly) CGFloat scale; @property(readonly) CGImageRef CGImage; - (UIImage *)imageWithRenderingMode:(NSInteger)m; - (void)drawInRect:(CGRect)r; - (void)drawAtPoint:(CGPoint)p;
@end
@interface UIBezierPath : NSObject
+ (instancetype)bezierPath; + (instancetype)bezierPathWithRect:(CGRect)r; + (instancetype)bezierPathWithOvalInRect:(CGRect)r; + (instancetype)bezierPathWithRoundedRect:(CGRect)r cornerRadius:(CGFloat)c; + (instancetype)bezierPathWithArcCenter:(CGPoint)c radius:(CGFloat)r startAngle:(CGFloat)a endAngle:(CGFloat)b clockwise:(BOOL)w; - (void)moveToPoint:(CGPoint)p; - (void)addLineToPoint:(CGPoint)p; - (void)addCurveToPoint:(CGPoint)p controlPoint1:(CGPoint)a controlPoint2:(CGPoint)b; - (void)addQuadCurveToPoint:(CGPoint)p controlPoint:(CGPoint)a; - (void)addArcWithCenter:(CGPoint)c radius:(CGFloat)r startAngle:(CGFloat)a endAngle:(CGFloat)b clockwise:(BOOL)w; - (void)closePath; - (void)fill; - (void)stroke; - (void)addClip; @property CGFloat lineWidth; @property CGLineCap lineCapStyle; @property CGLineJoin lineJoinStyle; @property(readonly) CGPathRef CGPath; @property(readonly) CGRect bounds; - (BOOL)containsPoint:(CGPoint)p; - (void)removeAllPoints;
@end
@interface NSParagraphStyle : NSObject
@end
@interface NSMutableParagraphStyle : NSParagraphStyle
@property NSTextAlignment alignment; @property CGFloat lineSpacing; @property NSLineBreakMode lineBreakMode;
@end
@interface NSString (UIKit)
- (CGSize)sizeWithAttributes:(NSDictionary *)a; - (void)drawAtPoint:(CGPoint)p withAttributes:(NSDictionary *)a; - (void)drawInRect:(CGRect)r withAttributes:(NSDictionary *)a; - (CGRect)boundingRectWithSize:(CGSize)s options:(NSInteger)o attributes:(NSDictionary *)a context:(id)c;
@end
@interface NSValue (UIKit)
+ (NSValue *)valueWithCGPoint:(CGPoint)p; + (NSValue *)valueWithCGRect:(CGRect)r; + (NSValue *)valueWithCGSize:(CGSize)s; @property(readonly) CGPoint CGPointValue; @property(readonly) CGRect CGRectValue; @property(readonly) CGSize CGSizeValue;
@end
@interface NSIndexPath (UIKit)
+ (instancetype)indexPathForRow:(NSInteger)r inSection:(NSInteger)s; + (instancetype)indexPathForItem:(NSInteger)r inSection:(NSInteger)s; @property(readonly) NSInteger row, item, section;
@end
@interface UIResponder : NSObject
- (UIResponder *)nextResponder; - (BOOL)becomeFirstResponder; - (BOOL)resignFirstResponder; - (BOOL)canBecomeFirstResponder; @property(readonly) BOOL isFirstResponder; - (void)touchesBegan:(NSSet *)t withEvent:(UIEvent *)e; - (void)touchesMoved:(NSSet *)t withEvent:(UIEvent *)e; - (void)touchesEnded:(NSSet *)t withEvent:(UIEvent *)e; - (void)touchesCancelled:(NSSet *)t withEvent:(UIEvent *)e;
@end
@interface UIResponder (Keys)
@property(readonly) NSArray *keyCommands;
@end
EXT NSString *const UIKeyInputUpArrow, *const UIKeyInputDownArrow, *const UIKeyInputLeftArrow, *const UIKeyInputRightArrow, *const UIKeyInputEscape;
@interface UIKeyCommand : NSObject
+ (instancetype)keyCommandWithInput:(NSString *)s modifierFlags:(NSInteger)m action:(SEL)a; @property(readonly) NSString *input;
@end
@interface UITouch : NSObject
- (CGPoint)locationInView:(UIView *)v; - (CGPoint)previousLocationInView:(UIView *)v; @property(readonly) UIView *view; @property(readonly) NSUInteger tapCount;
@end
@interface UIEvent : NSObject
- (NSSet *)allTouches;
@end
@interface NSLayoutConstraint : NSObject
+ (NSArray *)constraintsWithVisualFormat:(NSString *)f options:(NSUInteger)o metrics:(NSDictionary *)m views:(NSDictionary *)v; + (instancetype)constraintWithItem:(id)a attribute:(NSLayoutAttribute)x relatedBy:(NSLayoutRelation)r toItem:(id)b attribute:(NSLayoutAttribute)y multiplier:(CGFloat)m constant:(CGFloat)c; + (void)activateConstraints:(NSArray *)l; + (void)deactivateConstraints:(NSArray *)l; @property CGFloat constant; @property UILayoutPriority priority; @property(getter=isActive) BOOL active;
@end
@interface NSLayoutAnchor : NSObject
- (NSLayoutConstraint *)constraintEqualToAnchor:(NSLayoutAnchor *)a; - (NSLayoutConstraint *)constraintGreaterThanOrEqualToAnchor:(NSLayoutAnchor *)a; - (NSLayoutConstraint *)constraintLessThanOrEqualToAnchor:(NSLayoutAnchor *)a; - (NSLayoutConstraint *)constraintEqualToAnchor:(NSLayoutAnchor *)a constant:(CGFloat)c; - (NSLayoutConstraint *)constraintGreaterThanOrEqualToAnchor:(NSLayoutAnchor *)a constant:(CGFloat)c; - (NSLayoutConstraint *)constraintLessThanOrEqualToAnchor:(NSLayoutAnchor *)a constant:(CGFloat)c;
@end
@interface NSLayoutXAxisAnchor : NSLayoutAnchor
@end
@interface NSLayoutYAxisAnchor : NSLayoutAnchor
@end
@interface NSLayoutDimension : NSLayoutAnchor
- (NSLayoutConstraint *)constraintEqualToConstant:(CGFloat)c; - (NSLayoutConstraint *)constraintGreaterThanOrEqualToConstant:(CGFloat)c; - (NSLayoutConstraint *)constraintLessThanOrEqualToConstant:(CGFloat)c; - (NSLayoutConstraint *)constraintEqualToAnchor:(NSLayoutDimension *)a multiplier:(CGFloat)m; - (NSLayoutConstraint *)constraintEqualToAnchor:(NSLayoutDimension *)a multiplier:(CGFloat)m constant:(CGFloat)c;
@end
#define ANCHORS @property(readonly) NSLayoutXAxisAnchor *leadingAnchor, *trailingAnchor, *leftAnchor, *rightAnchor, *centerXAnchor; @property(readonly) NSLayoutYAxisAnchor *topAnchor, *bottomAnchor, *centerYAnchor, *firstBaselineAnchor, *lastBaselineAnchor; @property(readonly) NSLayoutDimension *widthAnchor, *heightAnchor;
@interface UILayoutGuide : NSObject
ANCHORS @property(readonly) CGRect layoutFrame; @property(readonly) UIView *owningView;
@end
@interface UIView : UIResponder
- (instancetype)initWithFrame:(CGRect)f; @property CGRect frame, bounds; @property CGPoint center; @property CGAffineTransform transform; @property CGFloat alpha; @property(getter=isHidden) BOOL hidden; @property(strong) UIColor *backgroundColor, *tintColor; @property BOOL clipsToBounds, opaque, autoresizesSubviews; @property(getter=isUserInteractionEnabled) BOOL userInteractionEnabled; @property(getter=isMultipleTouchEnabled) BOOL multipleTouchEnabled; @property NSInteger tag; @property UIViewContentMode contentMode; @property UIViewAutoresizing autoresizingMask; @property(readonly) UIView *superview; @property(readonly) NSArray<UIView *> *subviews; @property(readonly) UIWindow *window; @property(readonly) CALayer *layer; @property UIEdgeInsets layoutMargins; @property(readonly) UIEdgeInsets safeAreaInsets; @property BOOL translatesAutoresizingMaskIntoConstraints; ANCHORS @property(readonly) UILayoutGuide *safeAreaLayoutGuide, *layoutMarginsGuide; @property(readonly) NSArray *constraints; @property(copy) NSArray *gestureRecognizers;
+ (Class)layerClass; - (void)addSubview:(UIView *)v; - (void)insertSubview:(UIView *)v atIndex:(NSInteger)i; - (void)insertSubview:(UIView *)v belowSubview:(UIView *)w; - (void)insertSubview:(UIView *)v aboveSubview:(UIView *)w; - (void)removeFromSuperview; - (void)bringSubviewToFront:(UIView *)v; - (void)sendSubviewToBack:(UIView *)v; - (UIView *)viewWithTag:(NSInteger)t; - (BOOL)isDescendantOfView:(UIView *)v; - (void)didMoveToSuperview; - (void)didMoveToWindow; - (void)layoutSubviews; - (void)setNeedsLayout; - (void)layoutIfNeeded; - (void)drawRect:(CGRect)r; - (void)setNeedsDisplay; - (void)sizeToFit; - (CGSize)sizeThatFits:(CGSize)s; @property(readonly) CGSize intrinsicContentSize; - (void)invalidateIntrinsicContentSize; - (CGSize)systemLayoutSizeFittingSize:(CGSize)s; - (UIView *)hitTest:(CGPoint)p withEvent:(UIEvent *)e; - (BOOL)pointInside:(CGPoint)p withEvent:(UIEvent *)e; - (CGPoint)convertPoint:(CGPoint)p toView:(UIView *)v; - (CGPoint)convertPoint:(CGPoint)p fromView:(UIView *)v; - (CGRect)convertRect:(CGRect)r toView:(UIView *)v; - (void)addGestureRecognizer:(UIGestureRecognizer *)g; - (void)removeGestureRecognizer:(UIGestureRecognizer *)g; - (BOOL)endEditing:(BOOL)f; - (void)addConstraint:(NSLayoutConstraint *)c; - (void)addConstraints:(NSArray *)c; - (void)removeConstraint:(NSLayoutConstraint *)c; - (void)setContentHuggingPriority:(UILayoutPriority)p forAxis:(UILayoutConstraintAxis)a; - (void)setContentCompressionResistancePriority:(UILayoutPriority)p forAxis:(UILayoutConstraintAxis)a;
+ (void)animateWithDuration:(NSTimeInterval)d animations:(void (^)(void))a; + (void)animateWithDuration:(NSTimeInterval)d animations:(void (^)(void))a completion:(void (^)(BOOL f))c; + (void)animateWithDuration:(NSTimeInterval)d delay:(NSTimeInterval)w options:(UIViewAnimationOptions)o animations:(void (^)(void))a completion:(void (^)(BOOL f))c; + (void)animateWithDuration:(NSTimeInterval)d delay:(NSTimeInterval)w usingSpringWithDamping:(CGFloat)x initialSpringVelocity:(CGFloat)v options:(UIViewAnimationOptions)o animations:(void (^)(void))a completion:(void (^)(BOOL f))c; + (void)transitionWithView:(UIView *)v duration:(NSTimeInterval)d options:(UIViewAnimationOptions)o animations:(void (^)(void))a completion:(void (^)(BOOL f))c; + (void)performWithoutAnimation:(void (^)(void))a;
@end
typedef NS_ENUM(NSInteger, UIGestureRecognizerState) { UIGestureRecognizerStatePossible, UIGestureRecognizerStateBegan, UIGestureRecognizerStateChanged, UIGestureRecognizerStateEnded, UIGestureRecognizerStateCancelled, UIGestureRecognizerStateFailed };
@interface UIGestureRecognizer : NSObject
- (instancetype)initWithTarget:(id)t action:(SEL)a; - (void)addTarget:(id)t action:(SEL)a; @property(readonly) UIView *view; @property(readonly) UIGestureRecognizerState state; - (CGPoint)locationInView:(UIView *)v; @property(weak) id delegate; @property(getter=isEnabled) BOOL enabled; - (void)requireGestureRecognizerToFail:(UIGestureRecognizer *)g;
@end
@interface UITapGestureRecognizer : UIGestureRecognizer
@property NSUInteger numberOfTapsRequired;
@end
@interface UIPanGestureRecognizer : UIGestureRecognizer
- (CGPoint)translationInView:(UIView *)v; - (void)setTranslation:(CGPoint)p inView:(UIView *)v; - (CGPoint)velocityInView:(UIView *)v;
@end
@interface UILongPressGestureRecognizer : UIGestureRecognizer
@property NSTimeInterval minimumPressDuration;
@end
@interface UISwipeGestureRecognizer : UIGestureRecognizer
@property NSUInteger direction;
@end
enum { UISwipeGestureRecognizerDirectionRight = 1, UISwipeGestureRecognizerDirectionLeft = 2, UISwipeGestureRecognizerDirectionUp = 4, UISwipeGestureRecognizerDirectionDown = 8 };
@interface UILabel : UIView
@property(copy) NSString *text; @property(copy) NSAttributedString *attributedText; @property(strong) UIFont *font; @property(strong) UIColor *textColor, *shadowColor, *highlightedTextColor; @property CGSize shadowOffset; @property NSTextAlignment textAlignment; @property NSInteger numberOfLines; @property NSLineBreakMode lineBreakMode; @property BOOL adjustsFontSizeToFitWidth; @property CGFloat minimumScaleFactor, preferredMaxLayoutWidth; @property(getter=isEnabled) BOOL enabled;
@end
@interface UIImageView : UIView
- (instancetype)initWithImage:(UIImage *)i; @property(strong) UIImage *image; @property(copy) NSArray *animationImages; @property NSTimeInterval animationDuration; - (void)startAnimating; - (void)stopAnimating;
@end
@interface UIControl : UIView
@property(getter=isEnabled) BOOL enabled; @property(getter=isSelected) BOOL selected; @property(getter=isHighlighted) BOOL highlighted; @property(readonly) UIControlState state; - (void)addTarget:(id)t action:(SEL)a forControlEvents:(UIControlEvents)e; - (void)removeTarget:(id)t action:(SEL)a forControlEvents:(UIControlEvents)e; - (void)sendActionsForControlEvents:(UIControlEvents)e; - (void)addAction:(UIAction *)a forControlEvents:(UIControlEvents)e;
@end
typedef void (^UIActionHandler)(UIAction *a);
@interface UIMenuElement : NSObject
@property(readonly) NSString *title;
@end
@interface UIAction : UIMenuElement
+ (instancetype)actionWithHandler:(UIActionHandler)h; + (instancetype)actionWithTitle:(NSString *)t image:(UIImage *)i identifier:(NSString *)n handler:(UIActionHandler)h;
@end
@interface UIMenu : UIMenuElement
+ (UIMenu *)menuWithTitle:(NSString *)t children:(NSArray *)c;
@end
typedef NS_ENUM(NSInteger, UIButtonType) { UIButtonTypeCustom, UIButtonTypeSystem, UIButtonTypeDetailDisclosure, UIButtonTypeInfoLight, UIButtonTypeInfoDark, UIButtonTypeContactAdd };
@interface UIButtonConfiguration : NSObject
+ (instancetype)plainButtonConfiguration; + (instancetype)filledButtonConfiguration; + (instancetype)tintedButtonConfiguration; + (instancetype)grayButtonConfiguration; @property(copy) NSString *title; @property(strong) UIImage *image; @property(strong) UIColor *baseBackgroundColor, *baseForegroundColor; @property CGFloat imagePadding; @property NSInteger cornerStyle;
@end
@interface UIButton : UIControl
+ (instancetype)buttonWithType:(UIButtonType)t; + (instancetype)buttonWithConfiguration:(UIButtonConfiguration *)c primaryAction:(UIAction *)a; - (void)setTitle:(NSString *)t forState:(UIControlState)s; - (void)setTitleColor:(UIColor *)c forState:(UIControlState)s; - (void)setImage:(UIImage *)i forState:(UIControlState)s; - (void)setBackgroundImage:(UIImage *)i forState:(UIControlState)s; - (void)setAttributedTitle:(NSAttributedString *)t forState:(UIControlState)s; - (NSString *)titleForState:(UIControlState)s; @property(readonly) NSString *currentTitle; @property(readonly) UILabel *titleLabel; @property(readonly) UIImageView *imageView; @property UIEdgeInsets contentEdgeInsets, titleEdgeInsets, imageEdgeInsets; @property NSInteger contentHorizontalAlignment; @property(strong) UIMenu *menu; @property BOOL showsMenuAsPrimaryAction; @property(copy) UIButtonConfiguration *configuration;
@end
@protocol UITextFieldDelegate <NSObject>
@optional
- (BOOL)textFieldShouldReturn:(UITextField *)f; - (BOOL)textFieldShouldBeginEditing:(UITextField *)f; - (void)textFieldDidBeginEditing:(UITextField *)f; - (void)textFieldDidEndEditing:(UITextField *)f; - (BOOL)textField:(UITextField *)f shouldChangeCharactersInRange:(NSRange)r replacementString:(NSString *)s;
@end
@protocol UIScrollViewDelegate <NSObject>
@optional
- (void)scrollViewDidScroll:(UIScrollView *)s; - (void)scrollViewWillBeginDragging:(UIScrollView *)s; - (void)scrollViewDidEndDragging:(UIScrollView *)s willDecelerate:(BOOL)f; - (void)scrollViewDidEndDecelerating:(UIScrollView *)s; - (void)scrollViewDidEndScrollingAnimation:(UIScrollView *)s; - (UIView *)viewForZoomingInScrollView:(UIScrollView *)s;
@end
typedef NS_ENUM(NSInteger, UITextBorderStyle) { UITextBorderStyleNone, UITextBorderStyleLine, UITextBorderStyleBezel, UITextBorderStyleRoundedRect };
@interface UITextField : UIControl
@property(copy) NSString *text, *placeholder; @property(copy) NSAttributedString *attributedPlaceholder; @property(strong) UIFont *font; @property(strong) UIColor *textColor; @property NSTextAlignment textAlignment; @property UITextBorderStyle borderStyle; @property(weak) id<UITextFieldDelegate> delegate; @property(getter=isSecureTextEntry) BOOL secureTextEntry; @property NSInteger keyboardType, returnKeyType, clearButtonMode, autocorrectionType, autocapitalizationType, leftViewMode, rightViewMode; @property(strong) UIView *leftView, *rightView; @property(readonly) BOOL isEditing;
@end
@interface UIScrollView : UIView
@property CGSize contentSize; @property CGPoint contentOffset; @property UIEdgeInsets contentInset; @property(readonly) UIEdgeInsets adjustedContentInset; @property NSInteger contentInsetAdjustmentBehavior; @property(weak) id delegate; @property(getter=isScrollEnabled) BOOL scrollEnabled; @property(getter=isPagingEnabled) BOOL pagingEnabled; @property BOOL bounces, alwaysBounceVertical, showsVerticalScrollIndicator, showsHorizontalScrollIndicator; @property CGFloat zoomScale, minimumZoomScale, maximumZoomScale; - (void)setContentOffset:(CGPoint)p animated:(BOOL)f; - (void)scrollRectToVisible:(CGRect)r animated:(BOOL)f; @property(readonly) UILayoutGuide *contentLayoutGuide, *frameLayoutGuide; @property(strong) UIRefreshControl *refreshControl;
@end
@protocol UITextViewDelegate <UIScrollViewDelegate>
@optional
- (void)textViewDidChange:(UITextView *)t; - (void)textViewDidBeginEditing:(UITextView *)t; - (void)textViewDidEndEditing:(UITextView *)t; - (BOOL)textView:(UITextView *)t shouldChangeTextInRange:(NSRange)r replacementText:(NSString *)s;
@end
@interface UITextView : UIScrollView
@property(copy) NSString *text; @property(copy) NSAttributedString *attributedText; @property(strong) UIFont *font; @property(strong) UIColor *textColor; @property NSTextAlignment textAlignment; @property(getter=isEditable) BOOL editable; @property NSRange selectedRange; @property UIEdgeInsets textContainerInset;
@end
@interface UISwitch : UIControl
@property(getter=isOn) BOOL on; - (void)setOn:(BOOL)f animated:(BOOL)a; @property(strong) UIColor *onTintColor;
@end
@interface UISlider : UIControl
@property float value, minimumValue, maximumValue; @property BOOL continuous; - (void)setValue:(float)v animated:(BOOL)a; @property(strong) UIColor *minimumTrackTintColor;
@end
@interface UIStepper : UIControl
@property double value, minimumValue, maximumValue, stepValue;
@end
@interface UISegmentedControl : UIControl
- (instancetype)initWithItems:(NSArray *)l; @property NSInteger selectedSegmentIndex; @property(readonly) NSUInteger numberOfSegments; - (NSString *)titleForSegmentAtIndex:(NSUInteger)i;
@end
@interface UIPageControl : UIControl
@property NSInteger numberOfPages, currentPage; @property(strong) UIColor *pageIndicatorTintColor, *currentPageIndicatorTintColor;
@end
@interface UIProgressView : UIView
@property float progress; - (void)setProgress:(float)p animated:(BOOL)a; @property(strong) UIColor *progressTintColor, *trackTintColor;
@end
@interface UIActivityIndicatorView : UIView
- (instancetype)initWithActivityIndicatorStyle:(NSInteger)s; - (void)startAnimating; - (void)stopAnimating; @property BOOL hidesWhenStopped; @property(readonly) BOOL isAnimating; @property(strong) UIColor *color;
@end
@protocol UIPickerViewDataSource <NSObject>
- (NSInteger)numberOfComponentsInPickerView:(UIPickerView *)p; - (NSInteger)pickerView:(UIPickerView *)p numberOfRowsInComponent:(NSInteger)c;
@end
@protocol UIPickerViewDelegate <NSObject>
@optional
- (NSString *)pickerView:(UIPickerView *)p titleForRow:(NSInteger)r forComponent:(NSInteger)c; - (void)pickerView:(UIPickerView *)p didSelectRow:(NSInteger)r inComponent:(NSInteger)c;
@end
@interface UIPickerView : UIView
@property(weak) id<UIPickerViewDelegate> delegate; @property(weak) id<UIPickerViewDataSource> dataSource; - (void)reloadAllComponents; - (void)selectRow:(NSInteger)r inComponent:(NSInteger)c animated:(BOOL)a; - (NSInteger)selectedRowInComponent:(NSInteger)c;
@end
@interface UIDatePicker : UIControl
@property(strong) NSDate *date, *minimumDate, *maximumDate; @property NSInteger datePickerMode, preferredDatePickerStyle;
@end
@interface UIStackView : UIView
- (instancetype)initWithArrangedSubviews:(NSArray *)l; - (void)addArrangedSubview:(UIView *)v; - (void)removeArrangedSubview:(UIView *)v; @property(readonly) NSArray *arrangedSubviews; @property UILayoutConstraintAxis axis; @property NSInteger distribution, alignment; @property CGFloat spacing; @property(getter=isLayoutMarginsRelativeArrangement) BOOL layoutMarginsRelativeArrangement; - (void)setCustomSpacing:(CGFloat)s afterView:(UIView *)v;
@end
enum { UIStackViewDistributionFill, UIStackViewDistributionFillEqually, UIStackViewDistributionFillProportionally, UIStackViewDistributionEqualSpacing, UIStackViewDistributionEqualCentering }; enum { UIStackViewAlignmentFill, UIStackViewAlignmentLeading, UIStackViewAlignmentFirstBaseline, UIStackViewAlignmentCenter, UIStackViewAlignmentTrailing };
@interface UIVisualEffect : NSObject
@end
@interface UIBlurEffect : UIVisualEffect
+ (UIBlurEffect *)effectWithStyle:(NSInteger)s;
@end
@interface UIVisualEffectView : UIView
- (instancetype)initWithEffect:(UIVisualEffect *)e; @property(readonly) UIView *contentView;
@end
@interface UIRefreshControl : UIControl
- (void)beginRefreshing; - (void)endRefreshing; @property(readonly, getter=isRefreshing) BOOL refreshing;
@end
@interface UIScreen : NSObject
+ (UIScreen *)mainScreen; @property(readonly) CGRect bounds; @property(readonly) CGFloat scale;
@end
@interface UIDevice : NSObject
+ (UIDevice *)currentDevice; @property(readonly) NSString *name, *model, *systemName, *systemVersion; @property(readonly) NSInteger userInterfaceIdiom;
@end
@interface UIPasteboard : NSObject
+ (UIPasteboard *)generalPasteboard; @property(copy) NSString *string;
@end
@interface UIWindow : UIView
- (instancetype)initWithWindowScene:(UIWindowScene *)s; - (void)makeKeyAndVisible; @property(strong) UIViewController *rootViewController; @property(readonly) BOOL isKeyWindow; @property CGFloat windowLevel;
@end
typedef NS_ENUM(NSInteger, UIStatusBarStyle) { UIStatusBarStyleDefault, UIStatusBarStyleLightContent, UIStatusBarStyleDarkContent = 3 };
typedef NS_ENUM(NSInteger, UIModalPresentationStyle) { UIModalPresentationFullScreen, UIModalPresentationPageSheet, UIModalPresentationFormSheet, UIModalPresentationOverFullScreen = 5, UIModalPresentationAutomatic = -2 };
@interface UIViewController : UIResponder
- (instancetype)initWithNibName:(NSString *)n bundle:(NSBundle *)b; @property(strong) UIView *view; @property(readonly) UIView *viewIfLoaded; - (void)loadView; - (void)viewDidLoad; - (void)viewWillAppear:(BOOL)a; - (void)viewDidAppear:(BOOL)a; - (void)viewWillDisappear:(BOOL)a; - (void)viewDidDisappear:(BOOL)a; - (void)viewWillLayoutSubviews; - (void)viewDidLayoutSubviews; @property(copy) NSString *title; @property(readonly) UINavigationItem *navigationItem; @property(strong) UITabBarItem *tabBarItem; @property(readonly) UINavigationController *navigationController; @property(readonly) UITabBarController *tabBarController; @property(readonly) UIViewController *parentViewController, *presentedViewController, *presentingViewController; @property(readonly) NSArray *childViewControllers; - (void)addChildViewController:(UIViewController *)c; - (void)removeFromParentViewController; - (void)didMoveToParentViewController:(UIViewController *)c; - (void)willMoveToParentViewController:(UIViewController *)c; - (void)presentViewController:(UIViewController *)c animated:(BOOL)f completion:(void (^)(void))b; - (void)dismissViewControllerAnimated:(BOOL)f completion:(void (^)(void))b; @property UIModalPresentationStyle modalPresentationStyle; @property NSInteger modalTransitionStyle; @property(getter=isEditing) BOOL editing; - (void)setEditing:(BOOL)e animated:(BOOL)a; @property(readonly) UIBarButtonItem *editButtonItem; @property(copy) NSArray *toolbarItems; @property BOOL hidesBottomBarWhenPushed; @property NSUInteger edgesForExtendedLayout; - (UIStatusBarStyle)preferredStatusBarStyle; - (BOOL)prefersStatusBarHidden; - (void)setNeedsStatusBarAppearanceUpdate; @property UIEdgeInsets additionalSafeAreaInsets;
@end
@interface UIBarItem : NSObject
@property(copy) NSString *title; @property(strong) UIImage *image; @property(getter=isEnabled) BOOL enabled; @property NSInteger tag;
@end
typedef NS_ENUM(NSInteger, UIBarButtonSystemItem) { UIBarButtonSystemItemDone, UIBarButtonSystemItemCancel, UIBarButtonSystemItemEdit, UIBarButtonSystemItemSave, UIBarButtonSystemItemAdd, UIBarButtonSystemItemFlexibleSpace, UIBarButtonSystemItemFixedSpace, UIBarButtonSystemItemCompose, UIBarButtonSystemItemReply, UIBarButtonSystemItemAction, UIBarButtonSystemItemOrganize, UIBarButtonSystemItemBookmarks, UIBarButtonSystemItemSearch, UIBarButtonSystemItemRefresh, UIBarButtonSystemItemStop, UIBarButtonSystemItemCamera, UIBarButtonSystemItemTrash, UIBarButtonSystemItemPlay, UIBarButtonSystemItemPause };
@interface UIBarButtonItem : UIBarItem
- (instancetype)initWithTitle:(NSString *)t style:(NSInteger)s target:(id)o action:(SEL)a; - (instancetype)initWithImage:(UIImage *)i style:(NSInteger)s target:(id)o action:(SEL)a; - (instancetype)initWithBarButtonSystemItem:(UIBarButtonSystemItem)n target:(id)o action:(SEL)a; - (instancetype)initWithCustomView:(UIView *)v; @property(strong) UIColor *tintColor; @property CGFloat width;
@end
@interface UITabBarItem : UIBarItem
- (instancetype)initWithTitle:(NSString *)t image:(UIImage *)i tag:(NSInteger)n; - (instancetype)initWithTabBarSystemItem:(NSInteger)n tag:(NSInteger)t; @property(copy) NSString *badgeValue;
@end
@interface UINavigationItem : NSObject
@property(copy) NSString *title, *prompt; @property(strong) UIView *titleView; @property(strong) UIBarButtonItem *leftBarButtonItem, *rightBarButtonItem, *backBarButtonItem; @property(copy) NSArray *leftBarButtonItems, *rightBarButtonItems; @property BOOL hidesBackButton, leftItemsSupplementBackButton; @property NSInteger largeTitleDisplayMode; @property(strong) UISearchController *searchController;
@end
@interface UINavigationBar : UIView
@property(strong) UIColor *barTintColor; @property(getter=isTranslucent) BOOL translucent; @property NSInteger barStyle; @property(copy) NSDictionary *titleTextAttributes; @property BOOL prefersLargeTitles; + (instancetype)appearance;
@end
@interface UINavigationController : UIViewController
- (instancetype)initWithRootViewController:(UIViewController *)c; - (void)pushViewController:(UIViewController *)c animated:(BOOL)a; - (UIViewController *)popViewControllerAnimated:(BOOL)a; - (NSArray *)popToRootViewControllerAnimated:(BOOL)a; @property(copy) NSArray *viewControllers; @property(readonly) UIViewController *topViewController, *visibleViewController; @property(readonly) UINavigationBar *navigationBar; @property(getter=isNavigationBarHidden) BOOL navigationBarHidden; - (void)setNavigationBarHidden:(BOOL)h animated:(BOOL)a; - (void)setToolbarHidden:(BOOL)h animated:(BOOL)a; @property(weak) id delegate;
@end
@interface UITabBar : UIView
@property(readonly) NSArray *items; @property(strong) UIColor *barTintColor;
@end
@interface UITabBarController : UIViewController
@property(copy) NSArray *viewControllers; @property NSUInteger selectedIndex; @property(strong) UIViewController *selectedViewController; @property(readonly) UITabBar *tabBar; @property(weak) id delegate;
@end
typedef NS_ENUM(NSInteger, UIAlertActionStyle) { UIAlertActionStyleDefault, UIAlertActionStyleCancel, UIAlertActionStyleDestructive }; typedef NS_ENUM(NSInteger, UIAlertControllerStyle) { UIAlertControllerStyleActionSheet, UIAlertControllerStyleAlert };
@interface UIAlertAction : NSObject
+ (instancetype)actionWithTitle:(NSString *)t style:(UIAlertActionStyle)s handler:(void (^)(UIAlertAction *a))h; @property(getter=isEnabled) BOOL enabled; @property(readonly) NSString *title;
@end
@interface UIAlertController : UIViewController
+ (instancetype)alertControllerWithTitle:(NSString *)t message:(NSString *)m preferredStyle:(UIAlertControllerStyle)s; - (void)addAction:(UIAlertAction *)a; - (void)addTextFieldWithConfigurationHandler:(void (^)(UITextField *f))h; @property(readonly) NSArray<UITextField *> *textFields; @property(readonly) NSArray *actions;
@end
@interface UIAlertView : UIView
- (instancetype)initWithTitle:(NSString *)t message:(NSString *)m delegate:(id)d cancelButtonTitle:(NSString *)c otherButtonTitles:(NSString *)o, ...; - (void)show;
@end
typedef NS_ENUM(NSInteger, UITableViewStyle) { UITableViewStylePlain, UITableViewStyleGrouped, UITableViewStyleInsetGrouped }; typedef NS_ENUM(NSInteger, UITableViewCellStyle) { UITableViewCellStyleDefault, UITableViewCellStyleValue1, UITableViewCellStyleValue2, UITableViewCellStyleSubtitle };
typedef NS_ENUM(NSInteger, UITableViewCellAccessoryType) { UITableViewCellAccessoryNone, UITableViewCellAccessoryDisclosureIndicator, UITableViewCellAccessoryDetailDisclosureButton, UITableViewCellAccessoryCheckmark, UITableViewCellAccessoryDetailButton }; typedef NS_ENUM(NSInteger, UITableViewCellEditingStyle) { UITableViewCellEditingStyleNone, UITableViewCellEditingStyleDelete, UITableViewCellEditingStyleInsert }; enum { UITableViewRowAnimationFade, UITableViewRowAnimationAutomatic = 100 }; enum { UITableViewCellSelectionStyleNone, UITableViewCellSelectionStyleBlue, UITableViewCellSelectionStyleGray, UITableViewCellSelectionStyleDefault }; enum { UITableViewCellSeparatorStyleNone, UITableViewCellSeparatorStyleSingleLine };
@interface UITableViewCell : UIView
- (instancetype)initWithStyle:(UITableViewCellStyle)s reuseIdentifier:(NSString *)n; @property(readonly) UILabel *textLabel, *detailTextLabel; @property(readonly) UIImageView *imageView; @property(readonly) UIView *contentView; @property UITableViewCellAccessoryType accessoryType; @property(strong) UIView *accessoryView, *backgroundView, *selectedBackgroundView; @property NSInteger selectionStyle; @property(getter=isSelected) BOOL selected; - (void)setSelected:(BOOL)s animated:(BOOL)a; - (void)prepareForReuse; @property(readonly) NSString *reuseIdentifier;
@end
@protocol UITableViewDataSource <NSObject>
- (NSInteger)tableView:(UITableView *)t numberOfRowsInSection:(NSInteger)s; - (UITableViewCell *)tableView:(UITableView *)t cellForRowAtIndexPath:(NSIndexPath *)p;
@optional
- (NSInteger)numberOfSectionsInTableView:(UITableView *)t; - (NSString *)tableView:(UITableView *)t titleForHeaderInSection:(NSInteger)s; - (NSString *)tableView:(UITableView *)t titleForFooterInSection:(NSInteger)s; - (BOOL)tableView:(UITableView *)t canEditRowAtIndexPath:(NSIndexPath *)p; - (void)tableView:(UITableView *)t commitEditingStyle:(UITableViewCellEditingStyle)e forRowAtIndexPath:(NSIndexPath *)p; - (void)tableView:(UITableView *)t moveRowAtIndexPath:(NSIndexPath *)a toIndexPath:(NSIndexPath *)b;
@end
@protocol UITableViewDelegate <UIScrollViewDelegate>
@optional
- (void)tableView:(UITableView *)t didSelectRowAtIndexPath:(NSIndexPath *)p; - (void)tableView:(UITableView *)t didDeselectRowAtIndexPath:(NSIndexPath *)p; - (CGFloat)tableView:(UITableView *)t heightForRowAtIndexPath:(NSIndexPath *)p; - (UIView *)tableView:(UITableView *)t viewForHeaderInSection:(NSInteger)s; - (CGFloat)tableView:(UITableView *)t heightForHeaderInSection:(NSInteger)s; - (void)tableView:(UITableView *)t willDisplayCell:(UITableViewCell *)c forRowAtIndexPath:(NSIndexPath *)p;
@end
@interface UITableView : UIScrollView
- (instancetype)initWithFrame:(CGRect)f style:(UITableViewStyle)s; @property(weak) id<UITableViewDataSource> dataSource; @property CGFloat rowHeight, estimatedRowHeight, sectionHeaderHeight; @property(strong) UIView *tableHeaderView, *tableFooterView, *backgroundView; @property NSInteger separatorStyle; @property(strong) UIColor *separatorColor; @property BOOL allowsSelection, allowsMultipleSelection; @property(getter=isEditing) BOOL editing; - (void)setEditing:(BOOL)e animated:(BOOL)a; - (void)reloadData; - (void)registerClass:(Class)c forCellReuseIdentifier:(NSString *)n; - (__kindof UITableViewCell *)dequeueReusableCellWithIdentifier:(NSString *)n; - (__kindof UITableViewCell *)dequeueReusableCellWithIdentifier:(NSString *)n forIndexPath:(NSIndexPath *)p; - (__kindof UITableViewCell *)cellForRowAtIndexPath:(NSIndexPath *)p; - (NSIndexPath *)indexPathForCell:(UITableViewCell *)c; @property(readonly) NSArray *visibleCells, *indexPathsForVisibleRows; @property(readonly) NSIndexPath *indexPathForSelectedRow; - (NSInteger)numberOfRowsInSection:(NSInteger)s; @property(readonly) NSInteger numberOfSections; - (void)selectRowAtIndexPath:(NSIndexPath *)p animated:(BOOL)a scrollPosition:(NSInteger)s; - (void)deselectRowAtIndexPath:(NSIndexPath *)p animated:(BOOL)a; - (void)scrollToRowAtIndexPath:(NSIndexPath *)p atScrollPosition:(NSInteger)s animated:(BOOL)a; - (CGRect)rectForRowAtIndexPath:(NSIndexPath *)p; - (NSIndexPath *)indexPathForRowAtPoint:(CGPoint)p; - (void)beginUpdates; - (void)endUpdates; - (void)insertRowsAtIndexPaths:(NSArray *)l withRowAnimation:(NSInteger)a; - (void)deleteRowsAtIndexPaths:(NSArray *)l withRowAnimation:(NSInteger)a; - (void)reloadRowsAtIndexPaths:(NSArray *)l withRowAnimation:(NSInteger)a; - (void)reloadSections:(NSIndexSet *)l withRowAnimation:(NSInteger)a; - (void)moveRowAtIndexPath:(NSIndexPath *)a toIndexPath:(NSIndexPath *)b;
@end
@interface UITableViewController : UIViewController <UITableViewDataSource, UITableViewDelegate>
- (instancetype)initWithStyle:(UITableViewStyle)s; @property(strong) UITableView *tableView; @property BOOL clearsSelectionOnViewWillAppear; @property(strong) UIRefreshControl *refreshControl;
@end
@interface UICollectionReusableView : UIView
- (void)prepareForReuse;
@end
@interface UICollectionViewCell : UICollectionReusableView
@property(readonly) UIView *contentView; @property(getter=isSelected) BOOL selected; @property(strong) UIView *backgroundView, *selectedBackgroundView;
@end
@interface UICollectionViewLayoutAttributes : NSObject <NSCopying>
+ (instancetype)layoutAttributesForCellWithIndexPath:(NSIndexPath *)p; @property CGRect frame; @property CGPoint center; @property CGSize size; @property CGFloat alpha; @property CGAffineTransform transform; @property(strong) NSIndexPath *indexPath;
@end
@interface UICollectionViewLayout : NSObject
@property(readonly) UICollectionView *collectionView; - (void)invalidateLayout; - (void)prepareLayout; - (NSArray *)layoutAttributesForElementsInRect:(CGRect)r; - (UICollectionViewLayoutAttributes *)layoutAttributesForItemAtIndexPath:(NSIndexPath *)p; - (CGSize)collectionViewContentSize;
@end
@interface UICollectionViewFlowLayout : UICollectionViewLayout
@property CGSize itemSize, headerReferenceSize, footerReferenceSize; @property CGFloat minimumLineSpacing, minimumInteritemSpacing; @property UIEdgeInsets sectionInset; @property NSInteger scrollDirection;
@end
@protocol UICollectionViewDataSource <NSObject>
- (NSInteger)collectionView:(UICollectionView *)c numberOfItemsInSection:(NSInteger)s; - (UICollectionViewCell *)collectionView:(UICollectionView *)c cellForItemAtIndexPath:(NSIndexPath *)p;
@optional
- (NSInteger)numberOfSectionsInCollectionView:(UICollectionView *)c; - (UICollectionReusableView *)collectionView:(UICollectionView *)c viewForSupplementaryElementOfKind:(NSString *)k atIndexPath:(NSIndexPath *)p;
@end
@protocol UICollectionViewDelegate <UIScrollViewDelegate>
@optional
- (void)collectionView:(UICollectionView *)c didSelectItemAtIndexPath:(NSIndexPath *)p;
@end
@interface UICollectionView : UIScrollView
- (instancetype)initWithFrame:(CGRect)f collectionViewLayout:(UICollectionViewLayout *)l; @property(weak) id<UICollectionViewDataSource> dataSource; @property(strong) UICollectionViewLayout *collectionViewLayout; @property BOOL allowsMultipleSelection; - (void)reloadData; - (void)registerClass:(Class)c forCellWithReuseIdentifier:(NSString *)n; - (void)registerClass:(Class)c forSupplementaryViewOfKind:(NSString *)k withReuseIdentifier:(NSString *)n; - (__kindof UICollectionViewCell *)dequeueReusableCellWithReuseIdentifier:(NSString *)n forIndexPath:(NSIndexPath *)p; - (__kindof UICollectionReusableView *)dequeueReusableSupplementaryViewOfKind:(NSString *)k withReuseIdentifier:(NSString *)n forIndexPath:(NSIndexPath *)p; - (__kindof UICollectionViewCell *)cellForItemAtIndexPath:(NSIndexPath *)p; @property(readonly) NSArray *visibleCells, *indexPathsForSelectedItems; - (void)insertItemsAtIndexPaths:(NSArray *)l; - (void)deleteItemsAtIndexPaths:(NSArray *)l; - (void)reloadItemsAtIndexPaths:(NSArray *)l;
@end
@interface UICollectionViewController : UIViewController
- (instancetype)initWithCollectionViewLayout:(UICollectionViewLayout *)l; @property(strong) UICollectionView *collectionView;
@end
@protocol UISearchBarDelegate <NSObject>
@optional
- (void)searchBar:(UISearchBar *)b textDidChange:(NSString *)t; - (void)searchBarSearchButtonClicked:(UISearchBar *)b; - (void)searchBarCancelButtonClicked:(UISearchBar *)b;
@end
@interface UISearchBar : UIView
@property(copy) NSString *text, *placeholder; @property(weak) id<UISearchBarDelegate> delegate; @property BOOL showsCancelButton;
@end
@interface UIScene : UIResponder
@property(strong) id delegate;
@end
@interface UIWindowScene : UIScene
@property(readonly) NSArray *windows;
@end
@protocol UIApplicationDelegate <NSObject>
@optional
- (BOOL)application:(UIApplication *)a didFinishLaunchingWithOptions:(NSDictionary *)o; - (void)applicationDidBecomeActive:(UIApplication *)a; - (void)applicationWillResignActive:(UIApplication *)a; - (void)applicationDidEnterBackground:(UIApplication *)a; - (void)applicationWillTerminate:(UIApplication *)a; @property(nonatomic, strong) UIWindow *window;
@end
@interface UIApplication : UIResponder
+ (UIApplication *)sharedApplication; @property(weak) id<UIApplicationDelegate> delegate; @property(readonly) UIWindow *keyWindow; @property(readonly) NSArray *windows; @property(readonly) CGRect statusBarFrame; - (void)openURL:(NSURL *)u options:(NSDictionary *)o completionHandler:(void (^)(BOOL f))b; @property(getter=isIdleTimerDisabled) BOOL idleTimerDisabled;
@end
EXT NSDictionary *_NSDictionaryOfVariableBindings(NSString *names, id first, ...);
#define NSDictionaryOfVariableBindings(...) _NSDictionaryOfVariableBindings(@"" #__VA_ARGS__, __VA_ARGS__, nil)
