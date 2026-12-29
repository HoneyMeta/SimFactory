"""控制单元部件目录：编辑器的部件库、属性面板、I/O 表自动生成都从这里来。

坐标约定（单元局部坐标，单位 m）：原点在单元中心，x 向右（单元长度方向），y 向前（单元宽度方向），z 向上。
pos = [x, y, z]，rot = 绕竖直轴的转角（度，逆时针）。部件自身的"前方"：
  - 输送类：局部 +x 是正转方向；
  - 侧装类（传感器、推杆、摆臂、挡停）：动作/光束方向是局部 -y（装在输送线 +y 一侧、rot=0 时朝输送线中心）。
I/O 方向以 PLC 为准：传感器、按钮 = in（%I）；执行器、灯 = out（%Q）。
"""

from ..i18n import _tr
P = lambda label, t, default, unit='', help='', **kw: {'label': label, 't': t, 'default': default, 'unit': unit, 'help': help, **kw}  # noqa: E731

CONV = {'speed': P('速度', 'num', 0.3, 'm/s'), 'height': P('台面高度', 'num', 0.25, 'm', '台面离单元底面的高度'),
        'reversible': P('可反转', 'bool', False), 'motor': P('由电机驱动', 'text', '', help='填电机部件编号：输送速度跟随该电机；空表示自带正/反转输出'),
        'kw': P('电机功率', 'num', 0.37, 'kW')}
SENSOR = {'nc': P('常闭输出', 'bool', False, help='勾选后检测到物体时输出 0（常闭接法）')}
PANEL = {'label': P('铭牌文字', 'text', ''), 'color': P('颜色', 'enum', 'green', options={'green': '绿', 'red': '红', 'yellow': '黄', 'blue': '蓝', 'white': '白', 'black': '黑'})}
ACCEPT = P('接收条件', 'json', {}, help='只接收这些零件（分拣是否正确的依据）：{"color":"blue"}、{"material":"metal"}、{"kind":["box","part"]}、'
                                        '{"min_h":0.15}、{"max_h":0.15}；空表示都算正确')
PART_TPL = P('零件', 'json', [{'kind': 'box', 'color': 'blue', 'material': 'plastic', 'h': 0.2, 'w': 0.25, 'weight': 1}],
             help='按权重随机选一种：kind 种类（box/part/pallet/tote）、color 颜色、material 材质（metal/plastic）、h 高度 m、w 边长 m、weight 权重')

COMP_TYPES = {
    # ---------------- 输送 ----------------
    'belt_conveyor': {'label': '皮带输送机', 'cat': '输送', 'size': [2.0, 0.6], 'params': dict(CONV), 'surface': True,
                      'help': '零件沿局部 +x 方向输送；端头没有接续部件时零件会掉到地上'},
    'roller_conveyor': {'label': '滚筒输送机', 'cat': '输送', 'size': [2.0, 0.6], 'params': dict(CONV), 'surface': True},
    'curved_conveyor': {'label': '弯道输送机', 'cat': '输送', 'size': [1.2, 0.6], 'surface': True,
                        'params': {**CONV, 'radius': P('中心线半径', 'num', 0.9, 'm'), 'angle': P('转角', 'num', 90, '°', '正数左转（逆时针），负数右转')},
                        'help': 'pos 是弯道入口中心；rot 是入口处的输送方向；size[1] 是带宽'},
    'chain_transfer': {'label': '链式移载机', 'cat': '输送', 'size': [0.6, 0.6], 'surface': True,
                       'params': {'speed': P('移载速度', 'num', 0.3, 'm/s'), 'height': P('台面高度', 'num', 0.25, 'm'), 'reversible': P('可反向', 'bool', True),
                                  'kw': P('电机功率', 'num', 0.25, 'kW')},
                       'help': '放在滚筒线上：顶升后链条把零件沿局部 +y（或 -y）横移到旁边的线上；落下时零件随下面的滚筒走'},
    # ---------------- 出入口 ----------------
    'emitter': {'label': '发料器', 'cat': '出入口', 'size': [0.4, 0.4],
                'params': {'interval': P('发料间隔', 'expr', '6', 's', '可用分布函数，如 uniform(5,7)、expo(8)'), 'parts': PART_TPL,
                           'max': P('最多发料件数', 'int', 0, '件', '0 表示不限'), 'start_delay': P('首件延时', 'num', 1.0, 's'),
                           'trigger': P('触发方式', 'enum', 'auto', options={'auto': '按间隔自动', 'signal': 'PLC 输出上升沿放一件（料仓）'}),
                           'yaw': P('零件朝向', 'num', 0, '°')},
                'help': '在 pos 处放出零件（零件底面在 pos 的高度，之后自由落到下面的台面上）；出料口被占用时等待'},
    'remover': {'label': '收料器', 'cat': '出入口', 'size': [0.6, 0.6], 'params': {'accept': ACCEPT, 'depth': P('收料区高度', 'num', 0.6, 'm'), 'label': P('名称', 'text', '')},
                'help': '零件中心进入收料区（pos 起往上 depth 高的立方区域）就被收走并计数；可当分拣料箱'},
    'cell_entry': {'label': '单元入口', 'cat': '出入口', 'size': [0.4, 0.4],
                   'params': {'assign': P('零件属性', 'json', {}, help='整厂零件进入单元时的属性：{"by_type":{"A":{"color":"blue"}},"random":[{"color":"blue","weight":3},{"color":"green","weight":1}],"default":{"kind":"box"},"defect":{"color":"red"}}；defect 是带真实缺陷的整厂零件（如上道检测漏检）的外观'),
                              'trigger': P('触发方式', 'enum', 'auto', options={'auto': '上游有料就放', 'signal': 'PLC 输出上升沿放一件'}),
                              'min_gap': P('最小间隔', 'num', 2.0, 's')},
                   'help': '整厂上游的零件从这里进入单元'},
    'cell_exit': {'label': '单元出口', 'cat': '出入口', 'size': [0.6, 0.6],
                  'params': {'port': P('整厂出口', 'enum', 'out', options={'out': '合格出口 out', 'ng': '不合格出口 ng'}), 'accept': ACCEPT, 'depth': P('出口区高度', 'num', 0.6, 'm')},
                  'help': '零件到这里交回整厂下游队列；下游满时零件停在出口（单元"堵料"）'},
    # ---------------- 传感器 ----------------
    'diffuse_sensor': {'label': '漫反射光电', 'cat': '传感器', 'size': [0.06, 0.06], 'params': {'range': P('检测距离', 'num', 0.8, 'm'), **SENSOR},
                       'help': '光束从 pos 沿局部 -y 射出，零件挡住光束（且光束高度在零件高度范围内）就输出 1'},
    'retro_sensor': {'label': '对射/反射光电', 'cat': '传感器', 'size': [0.06, 0.06], 'params': {'range': P('光束长度', 'num', 0.8, 'm'), **SENSOR},
                     'help': '发射器在 pos，反射板在局部 -y 方向 range 处；光束被挡输出 1'},
    'capacitive': {'label': '电容接近开关', 'cat': '传感器', 'size': [0.05, 0.05], 'params': {'range': P('检测距离', 'num', 0.12, 'm'), **SENSOR},
                   'help': '近距离检测任何材质的零件'},
    'inductive': {'label': '电感接近开关', 'cat': '传感器', 'size': [0.05, 0.05], 'params': {'range': P('检测距离', 'num', 0.12, 'm'), **SENSOR},
                  'help': '只检测金属零件'},
    'vision_sensor': {'label': '视觉传感器', 'cat': '传感器', 'size': [0.12, 0.12],
                      'params': {'radius': P('视野半径', 'num', 0.1, 'm', '零件中心进入视野才识别'),
                                 'mode': P('输出编码', 'enum', 'color', options={'color': '颜色码', 'kind': '种类码', 'id': '种类×10+颜色'})},
                      'help': '装在输送线上方朝下看。颜色码：1 蓝 2 绿 3 灰 4 红 5 黄 6 橙 7 白 8 黑；种类码：1 箱 2 工件 3 托盘 4 周转箱；没有零件时为 0'},
    'height_sensor': {'label': '测高传感器', 'cat': '传感器', 'size': [0.1, 0.1], 'params': {'radius': P('测量范围半径', 'num', 0.08, 'm')},
                      'help': '装在上方朝下测量：输出零件高度（mm），没有零件时为 0'},
    'encoder': {'label': '编码器', 'cat': '传感器', 'size': [0.08, 0.08],
                'params': {'conveyor': P('所测输送机', 'text', ''), 'ppm': P('每米脉冲数', 'num', 1000, '脉冲/m')},
                'help': '输出所测输送机皮带走过的累计脉冲数（DINT，反转时递减）'},
    # ---------------- 执行器 ----------------
    'pusher': {'label': '推杆（气缸）', 'cat': '执行器', 'size': [0.3, 0.12],
               'params': {'stroke': P('行程', 'num', 0.8, 'm'), 'speed': P('速度', 'num', 1.0, 'm/s'), 'head': P('推板宽度', 'num', 0.4, 'm'),
                          'mode': P('控制方式', 'enum', 'single', options={'single': '单电控（伸出信号保持=伸出，断开=缩回）', 'double': '双电控（伸出/缩回两个信号）'})},
               'help': '推板沿局部 -y 伸出；装在输送线侧面，pos 是缩回时推板面的位置'},
    'stopper': {'label': '挡停', 'cat': '执行器', 'size': [0.06, 0.6],
                'params': {'width': P('挡板宽度', 'num', 0.6, 'm'), 'normally_up': P('常态升起', 'bool', False, help='勾选后输出信号为"落下"（得电放行）'),
                           'time': P('升降时间', 'num', 0.15, 's')},
                'help': '挡板横在输送线上（沿局部 y），升起时挡住零件'},
    'pivot_arm': {'label': '摆臂分拣', 'cat': '执行器', 'size': [0.9, 0.08],
                  'params': {'length': P('摆臂长度', 'num', 0.85, 'm'), 'angle': P('摆角', 'num', 45, '°'), 'speed': P('摆动速度', 'num', 180, '°/s')},
                  'help': '转轴在 pos，缩回时摆臂沿局部 +x 贴在输送线边上；摆出后斜挡在输送线上，把零件导向局部 -y 一侧'},
    'turntable': {'label': '转台', 'cat': '执行器', 'size': [0.9, 0.9],
                  'params': {'angle': P('转角', 'num', 90, '°'), 'speed': P('转速', 'num', 90, '°/s'), 'roll_speed': P('台面滚筒速度', 'num', 0.3, 'm/s'),
                             'height': P('台面高度', 'num', 0.25, 'm')},
                  'help': '圆形台面带滚筒：转动时带着零件一起转；滚筒沿台面当前方向输送'},
    'lift': {'label': '升降台', 'cat': '执行器', 'size': [0.8, 0.7],
             'params': {'height': P('下位台面高度', 'num', 0.25, 'm'), 'z_high': P('上位台面高度', 'num', 1.0, 'm'), 'speed': P('升降速度', 'num', 0.4, 'm/s'),
                        'roll_speed': P('台面滚筒速度', 'num', 0.3, 'm/s')},
             'help': '台面在两个高度之间升降，台面滚筒沿局部 ±x 输送'},
    'pick_place': {'label': '两轴取放机械手', 'cat': '执行器', 'size': [1.6, 0.3],
                   'params': {'mode': P('轴控制', 'enum', 'pneumatic', options={'pneumatic': '气动两位（伸出/下降）', 'servo': '伺服定位（输出目标位置 mm）'}),
                              'x_stroke': P('水平行程', 'num', 1.2, 'm'), 'z_stroke': P('垂直行程', 'num', 0.6, 'm'), 'z_top': P('吸盘最高点高度', 'num', 1.1, 'm'),
                              'x_speed': P('水平速度', 'num', 0.8, 'm/s'), 'z_speed': P('垂直速度', 'num', 0.5, 'm/s')},
                   'help': '横梁沿局部 +x 布置，pos 是 X=0 时吸盘中心的地面投影；吸盘从上方吸住零件'},
    'servo_axis': {'label': '伺服滑台', 'cat': '执行器', 'size': [1.2, 0.3],
                   'params': {'vmax': P('最高速度', 'num', 0.5, 'm/s'), 'accel': P('加减速度', 'num', 1.0, 'm/s²'),
                              'jog_speed': P('点动速度', 'num', 0.1, 'm/s'), 'home_speed': P('回原点速度', 'num', 0.1, 'm/s'),
                              'start': P('上电时滑台离左端', 'num', 0.42, 'm'),
                              'targets': P('打标目标位置', 'text', '200,500,800', 'mm', '打标头在这些位置（±0.5 mm）打的点算合格，用逗号分开')},
                   'help': '伺服驱动器 + 电机 + 丝杠滑台，驱动器带基本定位器：on 使能，就绪后 ready = 1；home 上升沿回原点（找左端的原点开关，'
                           '找到后实际位置 pos = 0）；go 上升沿按 vel_set（mm/s）走到 pos_set（µm），到位停稳后 in_pos = 1；jog_p / jog_n 按住点动；'
                           'halt 减速停；ack 上升沿复位故障；tool 是滑台上的打标头。软限位 0 … 行程 − 100 mm。'
                           '故障码 fault_code：1 正向硬限位、2 负向硬限位、3 没回原点就启动定位、4 目标超出软限位或速度为 0、5 跟随误差过大（卡住）'},
    'robot': {'label': '码垛机器人', 'cat': '执行器', 'size': [0.5, 0.5],
              'params': {'pick_x': P('取件点 x（相对底座）', 'num', 0.0, 'm'), 'pick_y': P('取件点 y（相对底座）', 'num', 1.1, 'm'),
                         'pallet': P('托盘台编号', 'text', 'PL1'), 'cols': P('每层列数', 'int', 3), 'rows': P('每层行数', 'int', 1),
                         'layers': P('层数', 'int', 2), 'speed': P('速度', 'num', 1.2, 'm/s'), 'z_safe': P('安全高度', 'num', 1.0, 'm'),
                         'zone': P('输送线危险区半径', 'num', 0.5, 'm', '手爪离取件点的水平距离小于这个值时 clear = 0')},
              'help': '自带控制器的码垛机器人，和线体 PLC 握手：就绪时 start 上升沿开始一个取放循环（取件点上方 → 下降吸取 → 抬起 → 放到托盘下一个位置 → 回原位），'
                      'busy 循环中，done 完成（保持到 start 断开）；clear 手臂在输送线危险区外（这时才能往取件位送下一件）；full 托盘满（满了不接受新循环），'
                      'swap 上升沿换托盘；alarm 报警（取件位没有零件、急停打断），reset 上升沿复位（急停打断的循环接着做完）'},
    'stacker_crane': {'label': '堆垛机', 'cat': '执行器', 'size': [3.0, 0.5],
                      'params': {'travel': P('行走长度', 'num', 3.0, 'm'), 'x_speed': P('行走速度', 'num', 1.0, 'm/s'), 'z_speed': P('升降速度', 'num', 0.6, 'm/s'),
                                 'fork_stroke': P('货叉行程', 'num', 0.7, 'm'), 'fork_speed': P('货叉速度', 'num', 0.5, 'm/s'),
                                 'rack': P('货架', 'text', ''), 'station_in': P('入库口 [x, z]', 'json', None, help='目标 0：沿轨道距离 x，货叉高度 z'),
                                 'station_out': P('出库口 [x, z]', 'json', None, help='目标 N+1'), 'targets': P('自定义目标点', 'json', [], help='[[x,z],...] 填了就不用货架自动生成')},
                      'help': '沿局部 +x 行走；目标号 0 = 入库口，1…N = 货架库位（从下往上逐层、每层从左往右），N+1 = 出库口；货叉向局部 +y（左叉）或 -y（右叉）伸出，"顶升"把货叉抬高 8 cm 托起货物'},
    'gripper': {'label': '夹爪', 'cat': '执行器', 'size': [0.3, 0.7], 'params': {'width': P('夹持区宽度', 'num', 0.7, 'm'), 'time': P('开合时间', 'num', 0.2, 's')},
                'help': '固定在输送线上方的夹紧装置：夹紧后零件不随输送线移动'},
    'motor': {'label': '电机', 'cat': '执行器', 'size': [0.4, 0.3],
              'params': {'reversible': P('正反转', 'bool', False), 'ramp': P('启动时间', 'num', 0.5, 's'), 'kw': P('功率', 'num', 1.5, 'kW')},
              'help': '交流电机 + 接触器 + 热继电器。输入 running 是接触器辅助触点，ol_ok 是热继电器常闭触点（过载时为 0）'},
    # ---------------- 面板 ----------------
    'button': {'label': '按钮', 'cat': '面板', 'size': [0.08, 0.08], 'params': {**PANEL, 'nc': P('常闭触点', 'bool', False, help='常闭：没按时为 1，按下为 0（停止按钮常用）')}},
    'switch': {'label': '旋钮开关', 'cat': '面板', 'size': [0.08, 0.08], 'params': {**PANEL, 'positions': P('档位', 'enum', 2, options={2: '两档', 3: '三档（左-中-右）'})}},
    'estop': {'label': '急停按钮', 'cat': '面板', 'size': [0.1, 0.1], 'params': {'label': P('铭牌文字', 'text', '急停'),
                                                                        'hardwired': P('硬线切断', 'bool', False, help='勾选后按下急停直接切断所有执行器（不经过 PLC）')},
              'help': '常闭触点：正常为 1，按下为 0；按下后自锁，需旋转复位'},
    'lamp': {'label': '指示灯', 'cat': '面板', 'size': [0.06, 0.06], 'params': dict(PANEL)},
    'display': {'label': '数码管', 'cat': '面板', 'size': [0.2, 0.08], 'params': {'label': P('铭牌文字', 'text', ''), 'digits': P('位数', 'int', 4)}},
    'potentiometer': {'label': '电位器', 'cat': '面板', 'size': [0.08, 0.08], 'params': {'label': P('铭牌文字', 'text', ''), 'max': P('满量程', 'int', 1000)}},
    # 7.0.2：通用变送器（液位、温度……）。过程值没有工艺模型时由操作面板的滑块或测试序列（set，工程单位）给
    'transmitter': {'label': '变送器', 'cat': '传感器', 'size': [0.12, 0.12],
                    'params': {'label': P('铭牌文字', 'text', ''),
                               'quantity': P('测量量', 'enum', 'level', options={'level': '液位', 'temperature': '温度', 'pressure': '压力', 'flow': '流量'}),
                               'lo': P('量程下限', 'num', 0.0), 'hi': P('量程上限', 'num', 100.0), 'unit': P('单位', 'text', '%'),
                               'value': P('初始过程值', 'num', 0.0, help='仿真开始时的液位、温度……（工程单位）；运行中在操作面板上拖动滑块改变')},
                    'help': '两线制变送器接模拟量输入模块：量程下限—上限对应 4–20 mA，模块读数 0–27648；超出量程时读数到 −4864（1.185 mA）或 '
                            '32511（22.81 mA）为止。过程值在操作面板上拖动设定，测试序列用 set 写工程值'},
    # ---------------- 货架/托盘 ----------------
    'rack': {'label': '货架', 'cat': '货架托盘', 'size': [2.4, 0.6], 'surface': True,
             'params': {'cols': P('列数', 'int', 4), 'rows': P('层数', 'int', 3), 'cell_h': P('层高', 'num', 0.5, 'm'), 'base': P('底层高度', 'num', 0.3, 'm'),
                        'fill': P('初始库存', 'json', [], help='[[列, 层, {"color":"blue"}], ...]（从 0 数起）')},
             'help': '库位沿局部 +x 排列，货架深度方向是局部 y'},
    'pallet': {'label': '托盘台', 'cat': '货架托盘', 'size': [0.9, 0.7], 'surface': True, 'params': {'height': P('台面高度', 'num', 0.3, 'm')},
               'help': '固定的码垛托盘：取放机械手把零件放在上面（可叠放）'},
    # ---------------- 7.0 包装工艺 ----------------
    'filler': {'label': '灌装阀', 'cat': '工艺设备', 'size': [0.3, 0.3],
               'params': {'rate': P('灌装速度', 'num', 0.25, '瓶/s', '每秒灌满一瓶的几分之几：0.25 = 4 s 灌满'),
                          'radius': P('对准范围', 'num', 0.03, 'm', '瓶子中心离喷嘴不超过这个距离才算对准')},
               'help': '喷嘴在 pos（pos 的 z 是喷嘴口高度），装在输送线正上方，配挡停把瓶子停在喷嘴下面。输出 valve 开阀；输入 level 是液位开关（灌到 97% 接通）、'
                       'tank_ok 是储液罐液位正常。阀开时下面没有瓶子 = 空灌，瓶子没停稳就灌 = 洒料'},
    'capper': {'label': '旋盖机', 'cat': '工艺设备', 'size': [0.4, 0.3],
               'params': {'time': P('旋盖循环时间', 'num', 1.6, 's'), 'radius': P('对准范围', 'num', 0.03, 'm'), 'caps': P('料斗瓶盖数', 'int', 500)},
               'help': '自带控制器的旋盖机，和线体 PLC 握手：start 上升沿开始一个循环，busy 循环中，done 完成（保持到 start 断开），'
                       'alarm 报警（缺盖、没瓶、扭矩不足），reset 上升沿复位报警。循环中瓶子必须停稳'},
    'labeler': {'label': '贴标机', 'cat': '工艺设备', 'size': [0.5, 0.3],
                'params': {'web_speed': P('送标速度', 'num', 0.3, 'm/s', '要和输送线速度一致'), 'label_len': P('标签长度', 'num', 0.06, 'm'),
                           'gap': P('标签间隙', 'num', 0.02, 'm'), 'tol': P('贴标位置公差', 'num', 0.02, 'm'), 'roll': P('标签卷张数', 'int', 400)},
                'help': '侧贴：剥标板尖在 pos，装在输送线侧面（同侧装光电的方向约定）。输出 feed 送标；输入 gap 是标签电眼（对准标签间隙 = 1，停标位），'
                        'low 是标签将尽。正确做法：物料电眼看到瓶子 → 延时到瓶子中心快到板尖 → 送标 → 标签电眼看到下一个间隙就停'},
    'check_sensor': {'label': '视觉检测', 'cat': '工艺设备', 'size': [0.12, 0.12],
                     'params': {'radius': P('视野半径', 'num', 0.05, 'm'),
                                'check': P('检测项', 'enum', 'all', options={'all': '灌装+盖+标签', 'fill': '灌装液位', 'cap': '瓶盖', 'label': '标签'})},
                     'help': '装在上方朝下看：detect 视野里有瓶子，ok 这个瓶子检测项都合格'},
    'case_packer': {'label': '装箱机', 'cat': '工艺设备', 'size': [1.2, 0.8],
                    'params': {'per_case': P('每箱瓶数', 'int', 6), 'time': P('装箱循环时间', 'num', 8.0, 's'),
                               'change': P('换箱时间', 'num', 1.5, 's'), 'cases': P('空纸箱数', 'int', 200),
                               'infeed': P('进瓶区长度', 'num', 0.2, 'm', '机器左端（局部 −x）这一段压在输送线末端上，瓶子进到这里就被推上分组台'),
                               'accept': ACCEPT},
                    'help': '自带控制器的装箱机，和线体 PLC 握手：ready（空纸箱到位）时，瓶子进到进瓶区就被推上分组台；'
                            '没就绪（装箱中、完成信号没撤、换箱、报警、缺纸箱）或分组台已经放满一箱时，进来的瓶子在进口被挡倒。'
                            'pack 上升沿：分组台上够一箱才开始装箱循环（抓起 → 放进纸箱 → 回位），不够就报警；busy 装箱中，'
                            'done 完成（保持到 pack 断开，断开后换箱），alarm 报警（不够一箱、缺纸箱），reset 上升沿复位报警'},
    # ---------------- 电气 ----------------
    'circuit': {'label': '电气控制电路', 'cat': '电气', 'size': [1.0, 0.6],
                'params': {'netlist': P('电路网表', 'text', 'start_stop', help='电路库里的网表编号（如 start_stop、fwd_rev、star_delta），也可以直接写网表内容'),
                           'edits': P('接线修改', 'json', {}, help='学生接线、改线的记录 {"add": [导线], "remove": [导线编号]}，由电路面板自动维护')},
                'help': '继电器—接触器控制电路（电路图、万用表、故障排查）；网表里的 PLC 输入/输出端子自动成为单元的 I/O'},
}
CATS = ['输送', '出入口', '传感器', '执行器', '面板', '货架托盘', '工艺设备', '电气']
ID_PREFIX = {'belt_conveyor': 'C', 'roller_conveyor': 'C', 'curved_conveyor': 'CC', 'chain_transfer': 'CT', 'emitter': 'E', 'remover': 'R', 'cell_entry': 'IN',
             'cell_exit': 'OUT', 'diffuse_sensor': 'S', 'retro_sensor': 'S', 'capacitive': 'CAP', 'inductive': 'IND', 'vision_sensor': 'V', 'height_sensor': 'H',
             'encoder': 'ENC', 'pusher': 'P', 'stopper': 'ST', 'pivot_arm': 'PA', 'turntable': 'T', 'lift': 'L', 'pick_place': 'PP', 'stacker_crane': 'SC',
             'gripper': 'G', 'motor': 'M', 'button': 'B', 'switch': 'SW', 'estop': 'ES', 'lamp': 'LP', 'display': 'D', 'potentiometer': 'POT', 'transmitter': 'TX', 'rack': 'RK',
             'pallet': 'PL', 'filler': 'FL', 'capper': 'CP', 'labeler': 'LB', 'check_sensor': 'VC', 'circuit': 'EC', 'robot': 'RB', 'servo_axis': 'AX', 'case_packer': 'PK'}
SENSORS = {'diffuse_sensor', 'retro_sensor', 'capacitive', 'inductive', 'vision_sensor', 'height_sensor', 'encoder', 'check_sensor'}
PROCESS = {'filler', 'capper', 'labeler', 'case_packer'}
PANEL_IN = {'button', 'switch', 'estop', 'potentiometer', 'transmitter'}
CONVEYORS = {'belt_conveyor', 'roller_conveyor', 'curved_conveyor'}
ACTUATORS = {'pusher', 'stopper', 'pivot_arm', 'turntable', 'lift', 'pick_place', 'stacker_crane', 'gripper', 'motor', 'chain_transfer'} | CONVEYORS

FAULTS = {'sensor_stuck_on': '传感器常通（一直为 1）', 'sensor_stuck_off': '传感器常断（一直为 0）', 'sensor_flicker': '传感器信号抖动',
          'wire_break': '断线（信号恒为 0）', 'actuator_jam': '执行器卡滞', 'actuator_slow': '执行器动作变慢', 'motor_overload': '电机过载跳闸',
          'consumable_out': '物料用完（料液 / 瓶盖 / 标签）', 'torque_low': '旋盖扭矩不足（离合器打滑）'}
# 7.0 工单：只设在 I/O 点上的故障（sensor_gap 输入、coil_open 输出）和设在输入字节组上的 in_common（见 sim.CellSim.inject）
FAULTS.update({'sensor_gap': '感应距离不对（接近开关装得太远，检测不到）', 'coil_open': '线圈烧坏（中间继电器 / 电磁阀不吸合）', 'in_common': '输入公共端断线（这一组输入全没信号）'})


EXT_SIGNALS: dict = {}       # 7.0 其他模块登记的部件类型 → signals(c)、可注入故障（变频器等，见文件末尾）
EXT_FAULTS: dict = {}


def faults_for(typ):
    """这类部件可以注入的故障。"""
    if typ in EXT_FAULTS:
        return list(EXT_FAULTS[typ])
    if typ == 'transmitter':
        return ['tx_offset', 'sensor_stuck_off', 'wire_break']
    if typ in SENSORS or typ in PANEL_IN:
        return ['sensor_stuck_on', 'sensor_stuck_off', 'sensor_flicker', 'wire_break']
    if typ in ('motor',) or typ in CONVEYORS or typ == 'chain_transfer':
        return ['actuator_jam', 'actuator_slow', 'motor_overload', 'wire_break']
    if typ in ('robot', 'servo_axis'):
        return ['actuator_jam', 'actuator_slow', 'wire_break']
    if typ in ACTUATORS:
        return ['actuator_jam', 'actuator_slow', 'wire_break']
    if typ == 'capper':
        return ['actuator_jam', 'actuator_slow', 'consumable_out', 'torque_low', 'wire_break']
    if typ in PROCESS:
        return ['actuator_jam', 'actuator_slow', 'consumable_out', 'wire_break']
    if typ in ('lamp', 'display', 'emitter', 'cell_entry', 'cell_exit'):
        return ['wire_break']
    return []


def param(c, k):
    """部件参数（含目录默认值）。"""
    p = c.get('params') or {}
    if k in p and p[k] is not None:
        return p[k]
    spec = COMP_TYPES.get(c.get('type'), {}).get('params', {}).get(k)
    return spec['default'] if spec else None


def signals(c):
    """部件的信号：{'in': [(信号, 类型, 说明)], 'out': [...]}，in/out 以 PLC 为准。"""
    t = c.get('type')
    if t in EXT_SIGNALS:
        return EXT_SIGNALS[t](c)
    g = lambda k: param(c, k)  # noqa: E731
    I, O = [], []
    if t in CONVEYORS:
        if not g('motor'):
            O.append(('fwd', 'BOOL', _tr('正转')))
            if g('reversible'):
                O.append(('rev', 'BOOL', _tr('反转')))
    elif t == 'chain_transfer':
        O += [('up', 'BOOL', _tr('顶升')), ('fwd', 'BOOL', _tr('链条正向（局部 +y）'))]
        if g('reversible'):
            O.append(('rev', 'BOOL', _tr('链条反向（局部 -y）')))
        I.append(('is_up', 'BOOL', _tr('已顶升')))
    elif t in ('emitter', 'cell_entry'):
        if g('trigger') == 'signal':
            O.append(('release', 'BOOL', _tr('放料（上升沿放一件）')))
        if t == 'cell_entry':
            I.append(('ready', 'BOOL', _tr('上游有料')))
    elif t == 'cell_exit':
        I.append(('busy', 'BOOL', _tr('出口占用（下游满）')))
    elif t in ('diffuse_sensor', 'retro_sensor', 'capacitive', 'inductive'):
        I.append(('detect', 'BOOL', _tr('检测到')))
    elif t == 'vision_sensor':
        I += [('detect', 'BOOL', _tr('视野内有零件')), ('code', 'INT', _tr('识别码'))]
    elif t == 'height_sensor':
        I.append(('value', 'INT', _tr('高度 mm')))
    elif t == 'encoder':
        I.append(('count', 'DINT', _tr('累计脉冲')))
    elif t == 'pusher':
        O.append(('extend', 'BOOL', _tr('伸出')))
        if g('mode') == 'double':
            O.append(('retract', 'BOOL', _tr('缩回')))
        I += [('front', 'BOOL', _tr('伸出到位')), ('back', 'BOOL', _tr('缩回到位'))]
    elif t == 'stopper':
        O.append(('lower', 'BOOL', _tr('落下放行')) if g('normally_up') else ('raise', 'BOOL', _tr('升起挡料')))
    elif t == 'pivot_arm':
        O.append(('turn', 'BOOL', _tr('摆出')))
        I += [('turned', 'BOOL', _tr('摆出到位')), ('home', 'BOOL', _tr('回位'))]
    elif t == 'turntable':
        O += [('turn', 'BOOL', _tr('转到转角位')), ('roll_fwd', 'BOOL', _tr('滚筒正转')), ('roll_rev', 'BOOL', _tr('滚筒反转'))]
        I += [('home', 'BOOL', _tr('在 0° 位')), ('turned', 'BOOL', _tr('在转角位')), ('part', 'BOOL', _tr('台面中央有零件'))]
    elif t == 'lift':
        O += [('up', 'BOOL', _tr('上升（断开下降）')), ('roll_fwd', 'BOOL', _tr('滚筒正转')), ('roll_rev', 'BOOL', _tr('滚筒反转'))]
        I += [('bottom', 'BOOL', _tr('在下位')), ('top', 'BOOL', _tr('在上位')), ('part', 'BOOL', _tr('台面中央有零件'))]
    elif t == 'pick_place':
        if g('mode') == 'servo':
            O += [('x_set', 'INT', _tr('水平目标 mm')), ('z_set', 'INT', _tr('下降目标 mm')), ('grip', 'BOOL', _tr('吸取'))]
            I += [('x_pos', 'INT', _tr('水平位置 mm')), ('z_pos', 'INT', _tr('下降位置 mm')), ('x_at', 'BOOL', _tr('水平到位')), ('z_at', 'BOOL', _tr('垂直到位（或已接触）')),
                  ('gripped', 'BOOL', _tr('已吸住'))]
        else:
            O += [('x_ext', 'BOOL', _tr('水平伸出')), ('z_down', 'BOOL', _tr('下降')), ('grip', 'BOOL', _tr('吸取'))]
            I += [('x_back', 'BOOL', _tr('水平缩回到位')), ('x_front', 'BOOL', _tr('水平伸出到位')), ('z_top', 'BOOL', _tr('上升到位')), ('z_bottom', 'BOOL', _tr('下降到位（或已接触）')),
                  ('gripped', 'BOOL', _tr('已吸住'))]
    elif t == 'stacker_crane':
        O += [('target', 'INT', _tr('目标号')), ('fork_left', 'BOOL', _tr('货叉左伸（+y）')), ('fork_right', 'BOOL', _tr('货叉右伸（-y）')), ('lift', 'BOOL', _tr('货叉顶升'))]
        I += [('at_target', 'BOOL', _tr('到达目标')), ('moving', 'BOOL', _tr('行走/升降中')), ('fork_home', 'BOOL', _tr('货叉在中位')), ('fork_left_end', 'BOOL', _tr('左伸到位')),
              ('fork_right_end', 'BOOL', _tr('右伸到位')), ('loaded', 'BOOL', _tr('货叉上有货')), ('pos', 'INT', _tr('当前所在目标号（不在目标点为 -1）'))]
    elif t == 'servo_axis':
        O += [('on', 'BOOL', _tr('伺服使能')), ('ack', 'BOOL', _tr('故障复位（上升沿）')), ('home', 'BOOL', _tr('回原点（上升沿）')),
              ('go', 'BOOL', _tr('启动定位（上升沿）')), ('pos_set', 'DINT', _tr('目标位置 µm')), ('vel_set', 'INT', _tr('定位速度 mm/s')),
              ('jog_p', 'BOOL', _tr('正向点动')), ('jog_n', 'BOOL', _tr('反向点动')), ('halt', 'BOOL', _tr('减速停止')), ('tool', 'BOOL', _tr('打标头动作'))]
        I += [('ready', 'BOOL', _tr('伺服就绪')), ('homed', 'BOOL', _tr('已回原点')), ('busy', 'BOOL', _tr('运动中')), ('in_pos', 'BOOL', _tr('定位完成')),
              ('fault', 'BOOL', _tr('伺服故障')), ('fault_code', 'INT', _tr('故障码')), ('pos', 'DINT', _tr('实际位置 µm'))]
    elif t == 'robot':
        O += [('start', 'BOOL', _tr('启动取放循环（上升沿）')), ('swap', 'BOOL', _tr('换托盘（上升沿）')), ('reset', 'BOOL', _tr('报警复位（上升沿）'))]
        I += [('ready', 'BOOL', _tr('就绪')), ('busy', 'BOOL', _tr('取放中')), ('done', 'BOOL', _tr('完成')), ('clear', 'BOOL', _tr('手臂在输送线危险区外')),
              ('full', 'BOOL', _tr('托盘满')), ('alarm', 'BOOL', _tr('报警'))]
    elif t == 'gripper':
        O.append(('close', 'BOOL', _tr('夹紧')))
        I += [('closed', 'BOOL', _tr('已夹紧')), ('holding', 'BOOL', _tr('夹住零件'))]
    elif t == 'motor':
        if g('reversible'):
            O += [('fwd', 'BOOL', _tr('正转接触器')), ('rev', 'BOOL', _tr('反转接触器'))]
        else:
            O.append(('run', 'BOOL', _tr('接触器')))
        I += [('running', 'BOOL', _tr('运行反馈')), ('ol_ok', 'BOOL', _tr('热继电器正常（常闭）'))]
    elif t == 'filler':
        O.append(('valve', 'BOOL', _tr('灌装阀')))
        I += [('level', 'BOOL', _tr('液位到位')), ('tank_ok', 'BOOL', _tr('储液罐液位正常'))]
    elif t == 'capper':
        O += [('start', 'BOOL', _tr('启动旋盖（上升沿）')), ('reset', 'BOOL', _tr('报警复位'))]
        I += [('ready', 'BOOL', _tr('就绪')), ('busy', 'BOOL', _tr('旋盖中')), ('done', 'BOOL', _tr('完成')), ('alarm', 'BOOL', _tr('报警'))]
    elif t == 'case_packer':
        O += [('pack', 'BOOL', _tr('启动装箱（上升沿，保持到完成）')), ('reset', 'BOOL', _tr('报警复位（上升沿）'))]
        I += [('ready', 'BOOL', _tr('空纸箱到位、可以进瓶')), ('busy', 'BOOL', _tr('装箱中')), ('done', 'BOOL', _tr('完成')), ('alarm', 'BOOL', _tr('报警'))]
    elif t == 'labeler':
        O.append(('feed', 'BOOL', _tr('送标')))
        I += [('gap', 'BOOL', _tr('标签电眼（间隙）')), ('low', 'BOOL', _tr('标签将尽'))]
    elif t == 'check_sensor':
        I += [('detect', 'BOOL', _tr('有瓶')), ('ok', 'BOOL', _tr('检测合格'))]
    elif t in ('button', 'estop'):
        I.append(('value', 'BOOL', _tr('触点')))
    elif t == 'switch':
        if int(g('positions') or 2) == 3:
            I += [('left', 'BOOL', _tr('左档')), ('right', 'BOOL', _tr('右档'))]
        else:
            I.append(('value', 'BOOL', _tr('接通')))
    elif t == 'potentiometer':
        I.append(('value', 'INT', _tr('旋钮值')))
    elif t == 'transmitter':
        I.append(('value', 'INT', _tr('测量值（模块读数 0–27648）')))
    elif t == 'lamp':
        O.append(('on', 'BOOL', _tr('点亮')))
    elif t == 'display':
        O.append(('value', 'INT', _tr('显示值')))
    elif t == 'circuit':
        pts = circuit_points(c)
        I += [(n, 'BOOL', desc) for n, _a, desc in pts['in']]
        O += [(n, 'BOOL', desc) for n, _a, desc in pts['out']]
    return {'in': I, 'out': O}


def circuit_points(c):
    """电路部件网表里的 PLC 端子：{'in': [(名, 建议地址, 说明)], 'out': [...]}；网表找不到时为空。
    PLC I/O 接线图（params.io_link）是按单元 I/O 表画出来的，自己不添 I/O。"""
    if (c.get('params') or {}).get('io_link'):
        return {'in': [], 'out': []}
    try:
        from ..circuit import netlist as N
        return N.plc_points(N.effective(c.get('params') or {}))
    except Exception:                                    # noqa: BLE001  网表坏了不影响单元目录
        return {'in': [], 'out': []}


def io_name(c, sig, n_total):
    """I/O 名：只有一个信号的传感器/面板件直接用部件编号，其余用 编号_信号。"""
    if n_total == 1 and (c['type'] in SENSORS or c['type'] in PANEL_IN or c['type'] in ('lamp', 'display')):
        return c['id']
    if c['type'] == 'circuit':                           # 电路的 PLC 点用网表里起的名字（SB1、KM1…）
        return sig
    return f"{c['id']}_{sig.upper()}"


# 静止时为 1 的到位/状态信号（设备在初始位置时接通）
IDLE_ON = {('pusher', 'back'), ('pivot_arm', 'home'), ('turntable', 'home'), ('lift', 'bottom'), ('stacker_crane', 'fork_home'),
           ('pick_place', 'x_back'), ('pick_place', 'z_top'), ('pick_place', 'x_at'), ('pick_place', 'z_at'), ('stacker_crane', 'at_target'),
           ('motor', 'ol_ok'), ('filler', 'tank_ok'), ('capper', 'ready'), ('labeler', 'gap'), ('robot', 'ready'), ('robot', 'clear'), ('case_packer', 'ready')}


def contact_of(c, sig, typ='BOOL', d='in'):
    """输入点的触点形式和"未操作时的值"：→ (contact 'NO'|'NC'|None, idle)。
    按钮按参数 nc；急停、热继电器是常闭；传感器按参数 nc（常闭输出 = 没检测到时为 1）；到位开关按设备初始位置。"""
    if d != 'in':
        return None, (False if typ == 'BOOL' else 0)
    if typ != 'BOOL':
        return None, 0
    t = c.get('type')
    nc = bool(param(c, 'nc')) if t in ('button',) or t in SENSORS else False
    if t == 'estop' or (t == 'motor' and sig == 'ol_ok'):
        nc = True
    idle = nc or (t, sig) in IDLE_ON
    return ('NC' if nc else 'NO'), (1 if idle else 0)


def annotate_io(cell: dict, io: list) -> list:
    """给 I/O 表每一行补上 contact（触点：NO 常开 / NC 常闭，只有开关量输入有）和 idle（未操作时的值），由部件参数决定。"""
    comps = {c['id']: c for c in cell.get('components') or []}
    for e in io:
        c = comps.get(e.get('comp'))
        if c is None:
            continue
        ct, idle = contact_of(c, e.get('signal'), e.get('type') or 'BOOL', e.get('dir'))
        if ct:
            e['contact'] = ct
        else:
            e.pop('contact', None)
        e['idle'] = idle
    return io


def nc_inputs(io: list) -> list:
    """常闭输入的名称（任务书里要专门说明）。"""
    return [e['name'] for e in io if e.get('dir') == 'in' and e.get('contact') == 'NC']


def _pref_addr(c, sig, d):
    """电路网表里给 PLC 端子写好的地址（%I0.0 / I0.0），其他部件没有。"""
    if c.get('type') != 'circuit':
        return None
    for n, a, _desc in circuit_points(c)[d]:
        if n == sig and a:
            a = str(a).strip().upper()
            return a if a.startswith('%') else '%' + a
    return None


def auto_io(cell: dict, keep: list | None = None) -> list:
    """按部件生成 I/O 表；keep 里已有的条目（按 部件+信号 匹配）保留名称和地址。
    BOOL 输入 %I0.0 起、输出 %Q0.0 起；INT/DINT 输入 %IW100 起、输出 %QW100 起（DINT 占 4 字节）。"""
    keep = keep if keep is not None else (cell.get('io') or [])
    old = {(e.get('comp'), e.get('signal')): e for e in keep}
    used = {e.get('addr') for e in keep if e.get('addr')}
    names = {e.get('name') for e in keep}
    out = []
    nb = {'in': 0, 'out': 0}
    nw = {'in': 100, 'out': 100}

    def next_bool(d):
        while True:
            a = f"%{'I' if d == 'in' else 'Q'}{nb[d] // 8}.{nb[d] % 8}"
            nb[d] += 1
            if a not in used:
                return a

    def next_word(d, size):
        while True:
            a = f"%{'I' if d == 'in' else 'Q'}{'D' if size == 4 else 'W'}{nw[d]}"
            nw[d] += size
            if a not in used:
                return a
    for c in cell.get('components') or []:
        s = signals(c)
        n = len(s['in']) + len(s['out'])
        for d in ('in', 'out'):
            for sig, typ, desc in s[d]:
                e = old.get((c['id'], sig))
                if e:
                    out.append(dict(e, dir=d, type=e.get('type') or typ))
                    continue
                nm = io_name(c, sig, n)
                while nm in names:
                    nm += '_'
                names.add(nm)
                pref = _pref_addr(c, sig, d)
                addr = pref if pref and pref not in used else (next_bool(d) if typ == 'BOOL' else next_word(d, 4 if typ == 'DINT' else 2))
                used.add(addr)
                out.append({'name': nm, 'dir': d, 'type': typ, 'addr': addr, 'comp': c['id'], 'signal': sig,
                            'comment': f"{c.get('label') or COMP_TYPES.get(c['type'], {}).get('label', c['type'])} {c['id']} {desc}"})
    return annotate_io(cell, out)


def public():
    return {'types': COMP_TYPES, 'cats': CATS, 'prefix': ID_PREFIX, 'faults': FAULTS,
            'signals': {t: signals({'type': t, 'id': 'X'}) for t in COMP_TYPES},
            'fault_kinds': {t: faults_for(t) for t in COMP_TYPES}}


# 7.0 变频器、水泵、压力变送器（vfactory/drive/catalog_ext.py）登记到上面的表里
from ..drive import catalog_ext as _drive_ext  # noqa: E402
_drive_ext.register(globals())

# 7.0 S9 传感器台：传感器型号、输出类型、背景参数，发料顺序（vfactory/sensors/catalog_ext.py）
from ..sensors import catalog_ext as _sensor_ext  # noqa: E402
_sensor_ext.register(globals())

# 7.2 数据采集练习：采集网关和现场设备（vfactory/daq/catalog_ext.py）
from ..daq import catalog_ext as _daq_ext  # noqa: E402
_daq_ext.register(globals())
