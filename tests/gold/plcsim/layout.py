"""Gold program memory layout (M area): name, type, byte (, bit). Used by record.py; gold.json carries a copy (layout)."""
IN = [  # inputs written by the recorder
    ('in_r1', 'Real', 100), ('in_r2', 'Real', 104), ('in_i1', 'Int', 108), ('in_i2', 'Int', 110), ('in_lo', 'Int', 112), ('in_hi', 'Int', 114),
    ('in_d1', 'DInt', 116), ('in_d2', 'DInt', 120), ('in_w1', 'Word', 124), ('in_w2', 'Word', 126), ('in_n', 'UInt', 128),
    ('in_x1', 'Bool', 130, 0), ('in_x2', 'Bool', 130, 1), ('in_x3', 'Bool', 130, 2), ('in_x4', 'Bool', 130, 3),
]
OUT = [  # outputs written by the program
    ('out_round', 'DInt', 200), ('out_ceil', 'DInt', 204), ('out_floor', 'DInt', 208), ('out_trunc', 'DInt', 212),
    ('out_norm', 'Real', 216), ('out_scale', 'Int', 220), ('out_r2i', 'Int', 222), ('out_r2d', 'DInt', 224),
    ('out_add', 'Int', 228), ('out_sub', 'Int', 230), ('out_mul', 'Int', 232), ('out_div', 'Int', 234), ('out_mod', 'Int', 236),
    ('out_abs', 'Int', 238), ('out_neg', 'Int', 240), ('out_limit', 'Int', 242), ('out_min', 'Int', 244), ('out_max', 'Int', 246),
    ('out_sel', 'Int', 248), ('out_d2i', 'Int', 250), ('out_w2i', 'Int', 252),
    ('out_shl', 'Word', 254), ('out_shr', 'Word', 256), ('out_rol', 'Word', 258), ('out_ror', 'Word', 260), ('out_swap', 'Word', 262),
    ('out_wand', 'Word', 264), ('out_wxor', 'Word', 266),
    ('out_dadd', 'DInt', 268), ('out_ddiv', 'DInt', 272), ('out_dmod', 'DInt', 276),
    ('out_rdiv', 'Real', 280), ('out_i2r', 'Real', 284), ('out_sqrt', 'Real', 288), ('out_rmul', 'Real', 292),
    ('out_scale_r', 'Real', 296), ('out_norm_r', 'Real', 300),
    ('out_cmp_gt', 'Bool', 304, 0), ('out_cmp_eq', 'Bool', 304, 1), ('out_cmp_ilt', 'Bool', 304, 2),
    ('out_scans', 'DInt', 310),
    ('out_q_ton', 'Bool', 314, 0), ('out_q_tof', 'Bool', 314, 1), ('out_q_tp', 'Bool', 314, 2), ('out_q_tonr', 'Bool', 314, 3),
    ('out_q_ctu', 'Bool', 314, 4), ('out_q_ctd', 'Bool', 314, 5), ('out_qu_ctud', 'Bool', 314, 6), ('out_qd_ctud', 'Bool', 314, 7),
    ('out_et_ton', 'Time', 316), ('out_et_tof', 'Time', 320), ('out_et_tp', 'Time', 324), ('out_et_tonr', 'Time', 328),
    ('out_cv_ctu', 'Int', 332), ('out_cv_ctd', 'Int', 334), ('out_cv_ctud', 'Int', 336), ('out_n_rt', 'Int', 338), ('out_n_ft', 'Int', 340),
]
SIZE = {'Real': 4, 'DInt': 4, 'Time': 4, 'Int': 2, 'UInt': 2, 'Word': 2}
LETTER = {4: 'D', 2: 'W'}
IN_START, IN_LEN = 100, 31
OUT_START, OUT_LEN = 200, 142


def addr(e):
    name, t, byte = e[:3]
    if t == 'Bool':
        return f'%M{byte}.{e[3]}'
    return f'%M{LETTER[SIZE[t]]}{byte}'
