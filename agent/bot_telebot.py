import config
import telebot
from telebot import apihelper

from lib.telegram import bot_session

bot_session.install(apihelper)
bot = telebot.TeleBot(config.token)
