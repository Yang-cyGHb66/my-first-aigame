"""
projectile.py —《英雄大作战 - 原型》弹道系统

提供：
    - Projectile          弹道基类（位置/速度/生命周期/包围盒/命中回调）
    - EnergyBall          能量弹（三层同心圆 + 拖尾 + 爆散特效）
    - Arrow               箭矢（线段 + 三角箭头 + 随速度旋转）
    - ProjectileManager   统一管理弹道更新、碰撞、绘制、清理

全局约定：
    PROJECTILES = []      兼容 player.py 的“注册到全局弹体列表”逻辑

依赖：
    - settings.py   常量
    - particle.py   粒子与镜头（可选，缺失时静默降级）
"""

import math

import pygame

import settings

# ---- 可选依赖：粒子模块（缺失时降级） ----
try:
    import particle as particle_module
except Exception:  # pragma: no cover
    particle_module = None


# ============================================================
# 全局弹道列表（兼容 player.release_skill 的注册方式）
# ============================================================
PROJECTILES = []


# ============================================================
# 一、弹道基类
# ============================================================
class Projectile:
    """
    弹道基类：
        - 统一的移动 / 生命周期 / 包围盒 / 命中处理
        - 子类只需重写 draw() 与（原可选的）on_hit()
    """

    def __init__(self, x, y, vx=0.0, vy=0.0,
                 radius=8, damage=0, owner=None,
                 lifetime=60, color=settings.WHITE):
        self.x = float(x)          # 中心坐标 X
        self.y = float(y)          # 中心坐标 Y
        self.vx = float(vx)        # 水平速度
        self.vy = float(vy)        # 垂直速度
        self.radius = radius       # 半径（用于绘制与包围盒）
        self.damage = damage       # 伤害值
        self.owner = owner         # 发射者（用于跳过自身碰撞）
        self.lifetime = lifetime   # 剩余存活帧数
        self.color = color         # 主色调
        self.active = True         # 是否存活

    # -------------------- 几何 --------------------
    @property
    def rect(self):
        """
        返回包围盒 Rect（以中心点向外扩展 radius）。
        注意：pygame.Rect 使用整数坐标，这里取 int 保证碰撞稳定。
        """
        r = self.radius
        return pygame.Rect(
            int(self.x - r),
            int(self.y - r),
            int(r * 2),
            int(r * 2),
        )

    # -------------------- 更新 --------------------
    def update(self):
        """
        每帧更新：
            1. 位置 += 速度
            2. lifetime -= 1
            3. 超出屏幕 或 生命耗尽 -> active = False
        """
        self.x += self.vx
        self.y += self.vy
        self.lifetime -= 1

        # 生命耗尽
        if self.lifetime <= 0:
            self.active = False

        # 出屏判定（留 60 像素裕量，避免“半出屏即消失”的突兀感）
        margin = 60
        if (self.x < -margin or self.x > settings.WIDTH + margin or
                self.y < -margin or self.y > settings.HEIGHT + margin):
            self.active = False

    # -------------------- 绘制 --------------------
    def draw(self, surface):
        """基类默认画一个实心圆，子类重写。"""
        pygame.draw.circle(surface, self.color,
                           (int(self.x), int(self.y)), self.radius)

    # -------------------- 命中 --------------------
    def on_hit(self, target):
        """
        命中处理，默认对 target 造成伤害。
        由于 owner 判断已在 Manager 层做过滤，这里不再重复判断。
        子类可覆盖以追加特效或特殊逻辑。
        """
        if target is None:
            return
        target.take_damage(self.damage, attacker=self.owner, knockback=True)

    # -------------------- 工具 --------------------
    def _emit(self, method_name, *args, **kwargs):
        """便捷调用 particle 模块的方法（容错）。"""
        if particle_module is None:
            return
        fn = getattr(particle_module, method_name, None)
        if fn is None:
            # 退化到通用 spawn
            fn = getattr(particle_module, "spawn", None)
        if fn is None:
            return
        try:
            fn(*args, **kwargs)
        except Exception:
            pass

    def _shake(self, magnitude, frames=5):
        """触发镜头震动（若 particle.camera 提供 shake）。"""
        if particle_module is None:
            return
        camera = getattr(particle_module, "camera", None)
        if camera is not None and hasattr(camera, "shake"):
            try:
                camera.shake(magnitude, frames=frames)
            except TypeError:
                try:
                    camera.shake(magnitude)
                except Exception:
                    pass
            except Exception:
                pass


# ============================================================
# 二、能量弹
# ============================================================
class EnergyBall(Projectile):
    """
    能量弹（技能弹体）：
        - radius=12, damage=DMG_SKILL, lifetime=60
        - 绘制三层同心圆：外圈半透明/中圈主色/内圈白色
        - 每帧生成一个拖尾粒子
        - 命中时爆散 10 个粒子 + 镜头震动
    """

    def __init__(self, x, y, direction=1, speed=12, damage=None, owner=None):
        super().__init__(
            x=x, y=y,
            vx=direction * speed, vy=0.0,
            radius=12,
            damage=damage if damage is not None else settings.DMG_SKILL,
            owner=owner,
            lifetime=60,
            color=settings.MP_BLUE,
        )
        self.direction = direction    # 供 enemy 检测弹道方向使用
        self._angle = 0.0             # 内圈旋转角度（视觉细节）

    # -------------------- 更新 --------------------
    def update(self):
        super().update()

        # 每帧拖尾：在当前位置生成一个小粒子
        if self.active and particle_module is not None:
            sp = getattr(particle_module, "spawn_trail", None)
            if sp is not None:
                try:
                    sp(self.x, self.y, self.color)
                except Exception:
                    pass
            else:
                self._emit("spawn", self.x, self.y)

        # 内圈旋转
        self._angle = (self._angle + 8) % 360

    # -------------------- 绘制 --------------------
    def draw(self, surface):
        """三层同心圆：外层半透明光晕 + 中层主色 + 内层白核。"""
        cx, cy = int(self.x), int(self.y)
        r = self.radius

        # 外层：半透明光晕（用带 alpha 的临时 surface 实现）
        glow = pygame.Surface((r * 4, r * 4), pygame.SRCALPHA)
        gx, gy = r * 2, r * 2
        pygame.draw.circle(glow, (*self.color[:3], 90), (gx, gy), int(r * 1.8))
        surface.blit(glow, (cx - r * 2, cy - r * 2))

        # 中层：主色实心圆
        pygame.draw.circle(surface, self.color, (cx, cy), r)

        # 内层：白色核心（略小，略有偏心制造高光感）
        pygame.draw.circle(surface, settings.WHITE, (cx - 1, cy - 1), max(2, r // 2))

    # -------------------- 命中 --------------------
    def on_hit(self, target):
        """命中：先造成伤害，再爆散粒子 + 镜头震动。"""
        # 造成伤害
        super().on_hit(target)

        # 爆散 10 个粒子
        if particle_module is not None:
            burst = getattr(particle_module, "spawn_burst", None)
            if burst is not None:
                try:
                    burst(self.x, self.y, count=10, color=self.color)
                except TypeError:
                    try:
                        burst(self.x, self.y, 10)
                    except Exception:
                        pass
                except Exception:
                    pass
            else:
                # 退化：逐个调用 spawn，随机散开
                import random
                for _ in range(10):
                    ang = random.uniform(0, math.tau)
                    dx = math.cos(ang) * random.uniform(1, 4)
                    dy = math.sin(ang) * random.uniform(1, 4)
                    self._emit("spawn", self.x, self.y, dx, dy)

        # 镜头震动
        self._shake(5, frames=5)


# ============================================================
# 三、箭矢
# ============================================================
class Arrow(Projectile):
    """
    箭矢：
        - 长度 30，宽度 4，damage=12，lifetime=80
        - 绘制：线段 + 三角形箭头，根据 vx/vy 计算旋转角度
    """

    LENGTH = 30   # 箭身长度（像素）
    WIDTH = 4     # 箭身宽度（像素）

    def __init__(self, x, y, vx=8.0, vy=0.0, owner=None):
        super().__init__(
            x=x, y=y,
            vx=vx, vy=vy,
            radius=self.LENGTH // 2,   # 用长度一半作为包围盒半径
            damage=12,
            owner=owner,
            lifetime=80,
            color=(200, 180, 120),
        )
        # 计算朝向角度（度），供绘制与调试使用
        self.angle = math.degrees(math.atan2(self.vy, self.vx))

    # -------------------- 更新 --------------------
    def update(self):
        super().update()
        # 若速度变化（例如子类引入重力），角度需每帧刷新
        if self.vx or self.vy:
            self.angle = math.degrees(math.atan2(self.vy, self.vx))

    # -------------------- 绘制 --------------------
    def draw(self, surface):
        """
        绘制箭矢：
            以中心为原点，沿速度方向画一条线段 + 三角形箭头。
            使用局部坐标顶点旋转，避免频繁创建 Surface。
        """
        # 单位方向向量与垂直向量
        if self.vx or self.vy:
            length = math.hypot(self.vx, self.vy)
            dx, dy = self.vx / length, self.vy / length
        else:
            dx, dy = 1.0, 0.0
        # 垂直方向（用于箭身宽度）
        px, py = -dy, dx

        half = self.LENGTH / 2
        half_w = self.WIDTH / 2

        # 尾端点与头部端点
        tail = (self.x - dx * half, self.y - dy * half)
        head = (self.x + dx * half, self.y + dy * half)

        # 箭身线段
        pygame.draw.line(surface, self.color,
                         (int(tail[0]), int(tail[1])),
                         (int(head[0]), int(head[1])),
                         self.WIDTH)

        # 三角箭头（三个点）
        tip = (self.x + dx * (half + 8), self.y + dy * (half + 8))
        left = (self.x + dx * (half - 2) + px * half_w * 2,
                self.y + dy * (half - 2) + py * half_w * 2)
        right = (self.x + dx * (half - 2) - px * half_w * 2,
                 self.y + dy * (half - 2) - py * half_w * 2)
        pygame.draw.polygon(surface, self.color, [
            (int(tip[0]), int(tip[1])),
            (int(left[0]), int(left[1])),
            (int(right[0]), int(right[1])),
        ])

        # 尾羽（两条短线）
        feather_back = (self.x - dx * (half + 2), self.y - dy * (half + 2))
        for sign in (1, -1):
            fb = (feather_back[0] + px * half_w * sign * 2,
                  feather_back[1] + py * half_w * sign * 2)
            pygame.draw.line(surface, (160, 130, 90),
                             (int(feather_back[0]), int(feather_back[1])),
                             (int(fb[0]), int(fb[1])), 2)

    # -------------------- 命中 --------------------
    def on_hit(self, target):
        """命中：造成伤害并生成少量火花。"""
        super().on_hit(target)
        if particle_module is not None:
            burst = getattr(particle_module, "spawn_burst", None)
            if burst is not None:
                try:
                    burst(self.x, self.y, count=5, color=self.color)
                except TypeError:
                    try:
                        burst(self.x, self.y, 5)
                    except Exception:
                        pass
                except Exception:
                    pass
            else:
                for _ in range(5):
                    self._emit("spawn", self.x, self.y)


# ============================================================
# 四、光刃（穿透型切割）
# ============================================================
class LightCrescent(Projectile):
    """
    光刃：高速飞行的月牙光刃。
        - 穿透：命中后不消失，可击中多名敌人（Manager 需为其放行穿透）
        - 视觉：月牙形（两段圆弧），带高光拖尾
    """
    PIERCE = True   # 供 Manager 判断是否穿透

    def __init__(self, x, y, direction=1, speed=18, damage=None, owner=None):
        super().__init__(
            x=x, y=y,
            vx=direction * speed, vy=0.0,
            radius=16,
            damage=damage if damage is not None else settings.DMG_LIGHT_BLADE,
            owner=owner,
            lifetime=45,
            color=(180, 255, 250),
        )
        self.direction = direction
        self._spin = 0.0
        self._hit_ids = set()   # 已命中的目标 id（穿透去重）

    def update(self):
        super().update()
        self._spin = (self._spin + 40) % 360
        if self.active and particle_module is not None:
            sp = getattr(particle_module, "spawn_trail", None)
            if sp is not None:
                try:
                    sp(self.x, self.y, self.color)
                except Exception:
                    pass

    def draw(self, surface):
        """绘制月牙：大白弧 + 内层亮弧。"""
        cx, cy = int(self.x), int(self.y)
        r = self.radius
        # 外层月牙：一段较粗的圆弧
        rect = pygame.Rect(cx - r, cy - r, r * 2, r * 2)
        start = 30 + (self._spin % 360)
        pygame.draw.arc(surface, self.color, rect, math.radians(start),
                        math.radians(start + 250), 6)
        # 内层亮弧
        rect2 = pygame.Rect(cx - r + 4, cy - r + 4, (r - 4) * 2, (r - 4) * 2)
        pygame.draw.arc(surface, settings.WHITE, rect2, math.radians(start),
                        math.radians(start + 250), 3)

    def on_hit(self, target):
        """穿透命中：造成伤害但不失效；同一目标只结算一次。"""
        if target is None:
            return
        if id(target) in self._hit_ids:
            return
        self._hit_ids.add(id(target))
        target.take_damage(self.damage, attacker=self.owner, knockback=False)
        if particle_module is not None:
            burst = getattr(particle_module, "spawn_burst", None)
            if burst is not None:
                try:
                    burst(self.x, self.y, count=4, color=self.color)
                except Exception:
                    pass


# ============================================================
# 五、火球（抛射 + 爆炸 AoE + 灼烧）
# ============================================================
class Fireball(Projectile):
    """
    火球：
        - 受重力抛物线飞行
        - 命中时产生 AoE 爆炸：对范围内所有敌人造成伤害并施加灼烧
    """
    PIERCE = False

    def __init__(self, x, y, direction=1, speed=10, damage=None, owner=None):
        super().__init__(
            x=x, y=y,
            vx=direction * speed, vy=-4.0,
            radius=13,
            damage=damage if damage is not None else settings.DMG_FIREBALL,
            owner=owner,
            lifetime=90,
            color=(255, 150, 40),
        )
        self.direction = direction
        self._angle = 0.0

    def update(self):
        # 受重力（抛物线）
        self.vy += 0.4
        super().update()
        self._angle = (self._angle + 15) % 360
        if self.active and particle_module is not None:
            sp = getattr(particle_module, "spawn_trail", None)
            if sp is not None:
                try:
                    sp(self.x, self.y, self.color)
                except Exception:
                    pass

    def draw(self, surface):
        """火球：橙色光晕 + 实心核 + 亮心。"""
        cx, cy = int(self.x), int(self.y)
        r = self.radius
        glow = pygame.Surface((r * 4, r * 4), pygame.SRCALPHA)
        pygame.draw.circle(glow, (255, 120, 30, 90), (r * 2, r * 2), int(r * 1.9))
        surface.blit(glow, (cx - r * 2, cy - r * 2))
        pygame.draw.circle(surface, self.color, (cx, cy), r)
        pygame.draw.circle(surface, (255, 230, 120), (cx, cy), max(3, r // 2))

    def on_hit(self, target):
        """命中：主目标受直击伤害，随后爆炸对范围敌人 AoE + 灼烧。"""
        # 主目标直击伤害
        if target is not None:
            target.take_damage(self.damage, attacker=self.owner, knockback=True)

        # 爆炸 AoE：对周围敌人造成范围伤害 + 灼烧
        self._explode()

        # 特效
        if particle_module is not None:
            burst = getattr(particle_module, "spawn_burst", None)
            if burst is not None:
                try:
                    burst(self.x, self.y, count=16, color=(255, 150, 40))
                except Exception:
                    pass
        self._shake(6, frames=6)

    def _explode(self):
        """对爆炸半径内的敌人造成 AoE 伤害与灼烧。"""
        radius = settings.FIREBALL_AOE_RADIUS
        cx, cy = self.x, self.y
        # 从全局弹道列表拿不到敌人，改为在所有已知实体里找（通过 owner 的 world 不便），
        # 这里交给 Manager 层：见 ProjectileManager.update 中的爆炸广播。
        # 为避免强耦合，本方法仅做视觉；实际 AoE 由 Manager 调 apply_explosion 处理。
        self._aoe_center = (cx, cy)
        self._aoe_radius = radius
        self._aoe_damage = settings.DMG_FIREBALL_AOE


# ============================================================
# 六、冰冻弹（命中施加减速/冰冻）
# ============================================================
class IceShard(Projectile):
    """
    冰冻弹：
        - 高速直线飞行
        - 命中时对目标施加强制冰冻（无法行动）
    """
    PIERCE = False

    def __init__(self, x, y, direction=1, speed=14, damage=None, owner=None):
        super().__init__(
            x=x, y=y,
            vx=direction * speed, vy=0.0,
            radius=10,
            damage=damage if damage is not None else settings.DMG_ICE,
            owner=owner,
            lifetime=70,
            color=(170, 230, 255),
        )
        self.direction = direction

    def update(self):
        super().update()
        if self.active and particle_module is not None:
            sp = getattr(particle_module, "spawn_trail", None)
            if sp is not None:
                try:
                    sp(self.x, self.y, self.color)
                except Exception:
                    pass

    def draw(self, surface):
        """冰冻弹：淡蓝光晕 + 六角冰晶感（用多边形近似）。"""
        cx, cy = int(self.x), int(self.y)
        r = self.radius
        glow = pygame.Surface((r * 4, r * 4), pygame.SRCALPHA)
        pygame.draw.circle(glow, (170, 230, 255, 80), (r * 2, r * 2), int(r * 1.9))
        surface.blit(glow, (cx - r * 2, cy - r * 2))
        pygame.draw.circle(surface, self.color, (cx, cy), r)
        pygame.draw.circle(surface, settings.WHITE, (cx, cy), max(3, r // 2))
        # 四周小刺（冰晶）
        for i in range(6):
            ang = math.radians(i * 60 + self.x * 0.5)
            ex = cx + int(math.cos(ang) * (r + 4))
            ey = cy + int(math.sin(ang) * (r + 4))
            pygame.draw.line(surface, self.color, (cx, cy), (ex, ey), 2)

    def on_hit(self, target):
        """命中：伤害 + 冰冻。"""
        if target is not None:
            target.take_damage(self.damage, attacker=self.owner, knockback=True)
            if hasattr(target, "apply_freeze"):
                target.apply_freeze()
        if particle_module is not None:
            burst = getattr(particle_module, "spawn_burst", None)
            if burst is not None:
                try:
                    burst(self.x, self.y, count=10, color=self.color)
                except Exception:
                    pass


# ============================================================
# 七、弹道管理器
# ============================================================
class ProjectileManager:
    """
    统一管理弹道：
        - projectiles 列表
        - add / update / draw / clear
        - 更新时自动与“非 owner 实体”碰撞检测

    碰撞检测逻辑：
        遍历每个弹道，对每个实体：
            1. 跳过 owner 本身（防止自己打自己）
            2. 跳过已死亡实体（take_damage 内部也会判断，但这里提前过滤省开销）
            3. 用 projectile.rect 与 entity.hurtbox 做 colliderect
            4. 命中则调用 on_hit(entity) 并置 active=False，跳出内层循环
        （当前设计：一个弹道只命中一个目标。若需穿透，改为不 break 并管理命中集合。）
    """

    def __init__(self):
        self.projectiles = []

    # -------------------- 添加 --------------------
    def add(self, projectile):
        """添加弹道，同时同步到全局 PROJECTILES，兼容 player.py 的注册方式。"""
        self.projectiles.append(projectile)
        # 若 player.py 曾把同一实例追加到全局列表，避免重复添加
        if projectile not in PROJECTILES:
            PROJECTILES.append(projectile)
        return projectile

        # -------------------- 更新 --------------------
    def update(self, entities):
        """
        更新所有弹道并做碰撞检测。
        参数：
            entities: 可碰撞实体列表（玩家、敌人等），需提供 hurtbox 与 take_damage

        穿透（PIERCE=True，如光刃）：命中后不失效，可继续命中其它目标；
            通过弹体自身 _hit_ids 对同一目标去重。
        爆炸（如火球）：命中后由 on_hit 标记 _aoe_center/_aoe_radius，
            Manager 在此对各实体应用 AoE 伤害 + 灼烧。
        """
        for proj in list(self.projectiles):
            # 已失效的弹道：跳过但先保留，clear() 负责移除
            if not proj.active:
                # 已失效的火球若尚未结算 AoE，先补结算
                self._resolve_pending_aoe(proj, entities)
                continue

            # 1) 移动与生命周期
            proj.update()

            # 更新后如果已失效（出屏/超时）且是火球落地，也应结算 AoE
            if not proj.active:
                self._resolve_pending_aoe(proj, entities)
                continue

            # 2) 碰撞检测
            is_pierce = getattr(proj, "PIERCE", False)
            proj_rect = proj.rect
            hit_any = False
            for entity in entities:
                # 跳过自身发射者
                if entity is proj.owner:
                    continue
                # 跳过已死亡实体
                if getattr(entity, "dead", False):
                    continue
                hurtbox = getattr(entity, "hurtbox", None)
                if hurtbox is None:
                    continue

                if proj_rect.colliderect(hurtbox):
                    proj.on_hit(entity)
                    hit_any = True
                    if not is_pierce:
                        proj.active = False
                        break
                    # 穿透：继续检查其它实体（on_hit 内部按 id 去重）

            # 3) 火球 AoE 结算（若本次命中触发了爆炸）
            self._resolve_pending_aoe(proj, entities)

    def _resolve_pending_aoe(self, proj, entities):
        """若弹体（火球）已登记爆炸中心，则对范围内实体施加 AoE 伤害与灼烧。"""
        center = getattr(proj, "_aoe_center", None)
        if center is None:
            return
        radius = getattr(proj, "_aoe_radius", 0)
        aoe_dmg = getattr(proj, "_aoe_damage", 0)
        # 清除标记，避免重复结算
        proj._aoe_center = None

        cx, cy = center
        for entity in entities:
            if entity is proj.owner:
                continue
            if getattr(entity, "dead", False):
                continue
            hurtbox = getattr(entity, "hurtbox", None)
            if hurtbox is None:
                continue
            # 实体中心到爆炸中心距离
            ex = hurtbox.centerx
            ey = hurtbox.centery
            if math.hypot(ex - cx, ey - cy) <= radius:
                # AoE 伤害（无击退）
                entity.take_damage(aoe_dmg, attacker=proj.owner, knockback=False)
                # 灼烧
                if hasattr(entity, "apply_burn"):
                    entity.apply_burn()

    # -------------------- 绘制 --------------------
    def draw(self, surface):
        """绘制所有存活弹道。"""
        for proj in self.projectiles:
            if proj.active:
                try:
                    proj.draw(surface)
                except Exception:
                    # 绘制异常不应中断主循环
                    pass

    # -------------------- 清理 --------------------
    def clear(self):
        """
        清除不活跃的弹道：
            - 从 self.projectiles 中移除
            - 同步从全局 PROJECTILES 中移除
        """
        self.projectiles = [p for p in self.projectiles if p.active]
        # 复用同一实例，避免外部持有 PROJECTILES 引用失效
        PROJECTILES[:] = [p for p in PROJECTILES if p.active]

    # -------------------- 查询 --------------------
    def count(self):
        """活跃弹道数。"""
        return sum(1 for p in self.projectiles if p.active)


# ============================================================
# 便捷函数（可选）：供 player.py / enemy.py 直接调用
# ============================================================
_DEFAULT_MANAGER = None


def get_manager():
    """获取全局默认管理器（惰性创建）。"""
    global _DEFAULT_MANAGER
    if _DEFAULT_MANAGER is None:
        _DEFAULT_MANAGER = ProjectileManager()
    return _DEFAULT_MANAGER


def spawn_energy_ball(x, y, direction, owner, speed=12, damage=None):
    """便捷：生成一枚能量弹并注册。"""
    ball = EnergyBall(x, y, direction=direction, speed=speed,
                      damage=damage, owner=owner)
    get_manager().add(ball)
    return ball


def spawn_arrow(x, y, vx=8.0, vy=0.0, owner=None):
    """便捷：生成一支箭矢并注册。"""
    arrow = Arrow(x, y, vx=vx, vy=vy, owner=owner)
    get_manager().add(arrow)
    return arrow


def spawn_light_crescent(x, y, direction, owner, speed=18, damage=None):
    """便捷：生成一道光刃并注册。"""
    p = LightCrescent(x, y, direction=direction, speed=speed,
                      damage=damage, owner=owner)
    get_manager().add(p)
    return p


def spawn_fireball(x, y, direction, owner, speed=10, damage=None):
    """便捷：生成一颗火球并注册。"""
    p = Fireball(x, y, direction=direction, speed=speed,
                 damage=damage, owner=owner)
    get_manager().add(p)
    return p


def spawn_ice_shard(x, y, direction, owner, speed=14, damage=None):
    """便捷：生成一枚冰冻弹并注册。"""
    p = IceShard(x, y, direction=direction, speed=speed,
                 damage=damage, owner=owner)
    get_manager().add(p)
    return p