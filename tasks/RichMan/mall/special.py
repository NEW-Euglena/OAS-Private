# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
import time
import re

from module.logger import logger
from module.atom.image import RuleImage

from tasks.GameUi.page import page_main, page_guild
from tasks.RichMan.mall.navbar import MallNavbar
from tasks.Component.Buy.buy import Buy
from tasks.RichMan.assets import RichManAssets
from tasks.RichMan.config import SpecialRoom


class Special(Buy, MallNavbar):

    def execute_special(self, con: SpecialRoom = None):
        if not con:
            con = self.config.rich_man.special_room
        if not con.enable:
            logger.info('[大富翁-杂货铺] 未启用')
            return
        if not self._enter_special():
            logger.warning('[大富翁-杂货铺] 进入特殊商店失败')
            return
        # 向下滑找到购买的物品
        totem_bought, medium_bought, low_handled = False, False, False
        verify_low = False
        verify_swipes = 0
        while 1:
            self.screenshot()
            if (verify_low or (not low_handled and con.low_bondling_discs > 0)) and self.appear(self.I_SP_LOW_SOLD_OUT):
                logger.info('[大富翁-杂货铺] 百物式盘已售罄')
                low_handled = True
                verify_low = False
            if not totem_bought and self.appear(self.I_SP_BUY_TOTEM):
                self._special_totom(con.totem_pass)
                totem_bought = True
            if not medium_bought and self.appear(self.I_SP_BUY_MEDIUM):
                self._special_medium(con.medium_bondling_discs)
                medium_bought = True
            if not low_handled and self.appear(self.I_SP_BUY_LOW):
                verify_low = self._special_low(con.low_bondling_discs)
                low_handled = True
                if verify_low:
                    # 领完奖励可能回到列表顶部，重新截图后只核对百物式盘，不再购买它。
                    continue

            if not verify_low and totem_bought and medium_bought and low_handled:
                logger.info('[大富翁-杂货铺] 所有商品已处理完成')
                break
            if verify_low and verify_swipes >= 6:
                logger.warning('[大富翁-杂货铺] 未确认百物式盘售罄，停止查找，不再购买')
                break
            if not verify_low and self.appear(self.I_SP_SWIPE_CHECK):
                # 如果滑动到底了
                logger.info('[大富翁-杂货铺] 已滑动到底部')
                break

            if self.swipe(self.S_SP_DOWN, interval=2):
                if verify_low:
                    verify_swipes += 1
                time.sleep(2)

    def _special_totom(self, totem_pass: bool):
        """
        购买御灵，要求必须下滑出现御灵
        :return:
        """
        logger.hr('购买御灵', 3)
        if not totem_pass:
            logger.info('[大富翁-杂货铺] 购买御灵未启用')
            return
        # 检查剩余数量
        buy_number = 40
        remain_number = self._special_check_remain(self.I_SP_BUY_TOTEM)
        if remain_number < buy_number:
            logger.warning(f'[大富翁-杂货铺] 御灵剩余数量不足: {remain_number}')
            if remain_number <= 0:
                logger.warning('[大富翁-杂货铺] 御灵剩余数量为 0')
                return
            buy_number = remain_number
        # 用金币买的没必要再检查金币
        # 购买
        self.buy_more(self.I_SP_BUY_TOTEM)
        time.sleep(1)

    def _special_medium(self, buy_number: int = 10):
        """
        购买中级盘，要求必须下滑出现中级盘
        :return:
        """
        logger.hr('购买中级盘', 3)
        if buy_number <= 0:
            logger.info('[大富翁-杂货铺] 购买中级盘未启用')
            return
        # 检查剩余数量
        remain_number = self._special_check_remain(self.I_SP_BUY_MEDIUM)
        if remain_number < buy_number:
            logger.warning(f'[大富翁-杂货铺] 中级盘剩余数量不足: {remain_number}')
            if remain_number <= 0:
                logger.warning('[大富翁-杂货铺] 中级盘剩余数量为 0')
                return
            buy_number = remain_number
        # 用金币买的没必要再检查金币
        # 购买 , 中级盘一次最多购买20个
        buy_max = 20
        logger.info(f'[大富翁-杂货铺] 购买数量: {buy_number}')
        if buy_number >= buy_max:
            buy_cycles_number = buy_number // buy_max
            buy_res_number = buy_number % buy_max
        else:
            buy_cycles_number = None
            buy_res_number = buy_number

        if buy_cycles_number:
            for i in range(buy_cycles_number):
                self.buy_more(self.I_SP_BUY_MEDIUM)
                time.sleep(0.5)
        if buy_res_number:
            self.buy_more(self.I_SP_BUY_MEDIUM, buy_res_number)
            time.sleep(0.5)

    def _special_low(self, buy_number: int = 10) -> bool:
        """百物式盘每批最多 50 个，每周 100 个。买完剩余额度后返回 True，交给列表核对售罄。"""
        logger.hr('购买低级盘', 3)
        if buy_number <= 0:
            logger.info('[大富翁-杂货铺] 购买低级盘未启用')
            return False
        remain_number = self._special_check_remain(self.I_SP_BUY_LOW)
        if not 0 < remain_number <= 100:
            logger.warning(f'[大富翁-杂货铺] 百物式盘剩余数量为零或识别异常: {remain_number}')
            return False
        buy_number = min(buy_number, remain_number)
        logger.info(f'[大富翁-杂货铺] 购买数量: {buy_number}')
        for offset in range(0, buy_number, 50):
            number = min(50, buy_number - offset)
            if not self.buy_more(self.I_SP_BUY_LOW, None if number == 50 else number):
                logger.warning('[大富翁-杂货铺] 百物式盘购买未成功，停止后续批次')
                return False
            time.sleep(0.5)
        return buy_number == remain_number

    def _special_check_remain(self, target: RuleImage):
        """
        检查这个种类的剩余， 要求必须这个出现在当前的页面
        :param target:
        :return:
        """
        upper_midpoint = target.roi_front[0] + target.roi_front[2] // 2, target.roi_front[1]
        # 重设roi
        roi = self.O_SP_RES_NUMBER.roi
        self.O_SP_RES_NUMBER.roi[0] = upper_midpoint[0] - roi[2] // 2
        self.O_SP_RES_NUMBER.roi[1] = upper_midpoint[1] - roi[3]
        # logger.info(f'图片的ROI是: {target.roi_front}')
        # logger.info(f'上中点是：{upper_midpoint}')
        # logger.info(f'数字的ROI是: {self.O_SP_RES_NUMBER.roi}')
        txt = self.O_SP_RES_NUMBER.ocr(self.device.image)
        txt = txt.replace('？', '2').replace('?', '2').replace(':', '；').replace('火', '次').replace('教', '数').replace('刺', '剩').replace('头', '买')
        match = re.search(r'(\d+)', txt)
        result = int(match.group(1)) if match else 0
        logger.info(f'[大富翁-杂货铺] 剩余数量: [{result}]')
        return result


if __name__ == '__main__':
    from module.config.config import Config
    from module.device.device import Device

    c = Config('oas1')
    d = Device(c)
    t = Special(c, d)

    t.execute_special()
