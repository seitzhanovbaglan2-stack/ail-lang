// The part of QuartzCore that the sample programs use, written for this project.
#pragma once
#include "../Foundation/Foundation.h"
typedef double CFTimeInterval;
typedef struct { CGFloat m11, m12, m13, m14, m21, m22, m23, m24, m31, m32, m33, m34, m41, m42, m43, m44; } CATransform3D;
EXT const CATransform3D CATransform3DIdentity; EXT CATransform3D CATransform3DMakeRotation(CGFloat, CGFloat, CGFloat, CGFloat), CATransform3DMakeScale(CGFloat, CGFloat, CGFloat), CATransform3DMakeTranslation(CGFloat, CGFloat, CGFloat), CATransform3DRotate(CATransform3D, CGFloat, CGFloat, CGFloat, CGFloat);
EXT CFTimeInterval CACurrentMediaTime(void);
EXT NSString *const kCAMediaTimingFunctionLinear, *const kCAMediaTimingFunctionEaseIn, *const kCAMediaTimingFunctionEaseOut, *const kCAMediaTimingFunctionEaseInEaseOut, *const kCALineCapRound, *const kCALineJoinRound, *const kCAFillModeForwards, *const kCAAlignmentCenter;
typedef NS_OPTIONS(NSUInteger, CACornerMask) { kCALayerMinXMinYCorner = 1, kCALayerMaxXMinYCorner = 2, kCALayerMinXMaxYCorner = 4, kCALayerMaxXMaxYCorner = 8 };
@class CAAnimation;
@interface CAMediaTimingFunction : NSObject
+ (instancetype)functionWithName:(NSString *)name;
@end
@interface CALayer : NSObject
+ (instancetype)layer;
@property CGRect frame, bounds; @property CGPoint position, anchorPoint; @property CGFloat zPosition, cornerRadius, borderWidth, shadowRadius, contentsScale; @property float opacity, shadowOpacity; @property(getter=isHidden) BOOL hidden; @property BOOL masksToBounds; @property CACornerMask maskedCorners;
@property CGColorRef backgroundColor, borderColor, shadowColor; @property CGSize shadowOffset; @property CATransform3D transform; @property(strong) id contents; @property(readonly) CALayer *superlayer; @property(copy) NSArray *sublayers; @property(strong) CALayer *mask; @property(weak) id delegate;
- (void)setAffineTransform:(CGAffineTransform)m; - (CGAffineTransform)affineTransform; - (void)addSublayer:(CALayer *)l; - (void)insertSublayer:(CALayer *)l atIndex:(unsigned)i; - (void)removeFromSuperlayer; - (void)setNeedsDisplay; - (void)addAnimation:(CAAnimation *)a forKey:(NSString *)k; - (void)removeAllAnimations; - (void)removeAnimationForKey:(NSString *)k; - (CAAnimation *)animationForKey:(NSString *)k; - (NSArray *)animationKeys; - (instancetype)presentationLayer; - (void)renderInContext:(CGContextRef)c;
@end
@interface CAShapeLayer : CALayer
@property CGPathRef path; @property CGColorRef fillColor, strokeColor; @property CGFloat lineWidth, strokeStart, strokeEnd; @property(copy) NSString *lineCap, *lineJoin; @property(copy) NSArray *lineDashPattern;
@end
@interface CAGradientLayer : CALayer
@property(copy) NSArray *colors, *locations; @property CGPoint startPoint, endPoint;
@end
@interface CATextLayer : CALayer
@property(copy) id string; @property CGFloat fontSize; @property CGColorRef foregroundColor; @property(copy) NSString *alignmentMode;
@end
@interface CAAnimation : NSObject
+ (instancetype)animation; @property CFTimeInterval duration, beginTime; @property float repeatCount; @property BOOL autoreverses, removedOnCompletion; @property(copy) NSString *fillMode; @property(strong) id delegate; @property(strong) CAMediaTimingFunction *timingFunction;
@end
@interface CABasicAnimation : CAAnimation
+ (instancetype)animationWithKeyPath:(NSString *)p; @property(strong) id fromValue, toValue, byValue;
@end
@interface CAKeyframeAnimation : CAAnimation
+ (instancetype)animationWithKeyPath:(NSString *)p; @property(copy) NSArray *values, *keyTimes; @property CGPathRef path;
@end
@interface CAAnimationGroup : CAAnimation
@property(copy) NSArray *animations;
@end
@interface CATransaction : NSObject
+ (void)begin; + (void)commit; + (void)setCompletionBlock:(void (^)(void))b; + (void)setAnimationDuration:(CFTimeInterval)d; + (void)setDisableActions:(BOOL)f;
@end
@interface CADisplayLink : NSObject
+ (instancetype)displayLinkWithTarget:(id)t selector:(SEL)s; - (void)addToRunLoop:(NSRunLoop *)r forMode:(NSString *)m; - (void)invalidate; @property(readonly) CFTimeInterval timestamp, duration; @property(getter=isPaused) BOOL paused;
@end
@interface NSValue (CATransform3D)
+ (NSValue *)valueWithCATransform3D:(CATransform3D)t;
@end
