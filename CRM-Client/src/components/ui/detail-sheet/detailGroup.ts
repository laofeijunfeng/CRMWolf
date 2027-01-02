/** 一张白卡的数据状态：首次加载 / 加载失败时卡片压成卡头一行；已有数据时的刷新仍是 ready */
export type DetailGroupState = 'ready' | 'loading' | 'error'
