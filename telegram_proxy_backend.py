"""
Telegram Proxy Bot - Backend API
Автоматическая ротация прокси для Telegram Mini App
"""

from flask import Flask, jsonify, request
from flask_cors import CORS
import requests
import time
import threading
import logging
from datetime import datetime

# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

app = Flask(__name__)
CORS(app)  # Разрешаем запросы из Telegram Mini App


class ProxyManager:
    """Менеджер прокси с автоматической ротацией"""

    def __init__(self):
        self.proxy_list = []
        self.current_proxy = None
        self.current_index = 0
        self.failed_proxies = set()
        self.last_update = None
        self.stats = {
            'total_proxies': 0,
            'working_proxies': 0,
            'failed_proxies': 0,
            'current_uptime': 0
        }

        # Источники бесплатных прокси
        self.proxy_sources = [
            'https://api.proxyscrape.com/v2/?request=displayproxies&protocol=socks5&timeout=10000&country=all',
            'https://api.proxyscrape.com/v2/?request=displayproxies&protocol=socks4&timeout=10000&country=all',
            'https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/socks5.txt',
            'https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/socks4.txt',
        ]

    def fetch_proxies(self):
        """Загрузить список прокси"""
        logger.info("🔄 Загрузка списка прокси...")
        new_proxies = []

        for source in self.proxy_sources:
            try:
                response = requests.get(source, timeout=10)
                if response.status_code == 200:
                    proxies = response.text.strip().split('\n')
                    for proxy in proxies:
                        proxy = proxy.strip()
                        if proxy and ':' in proxy and proxy not in self.failed_proxies:
                            new_proxies.append(proxy)
                    logger.info(f"✓ Загружено {len(proxies)} прокси из источника")
            except Exception as e:
                logger.error(f"✗ Ошибка загрузки: {e}")

        # Убираем дубликаты
        self.proxy_list = list(set(new_proxies))
        self.stats['total_proxies'] = len(self.proxy_list)
        self.last_update = datetime.now()

        logger.info(f"📊 Всего доступно прокси: {len(self.proxy_list)}")
        return len(self.proxy_list) > 0

    def test_proxy(self, proxy, timeout=5):
        """Проверить работоспособность прокси через реальный запрос"""
        try:
            import socks
            import socket as sock_module

            host, port = proxy.split(':')
            port = int(port)

            # Создаем SOCKS5 соединение
            socks.set_default_proxy(socks.SOCKS5, host, port)
            socket = socks.socksocket()
            socket.settimeout(timeout)

            # Пробуем подключиться к Telegram
            try:
                socket.connect(("149.154.167.51", 443))  # Telegram server
                socket.close()
                logger.info(f"✓ Прокси {proxy} работает с Telegram")
                return True
            except:
                socket.close()
                logger.warning(f"✗ Прокси {proxy} не работает с Telegram")
                return False

        except ImportError:
            # Если нет библиотеки PySocks, используем простую проверку
            try:
                import socket
                host, port = proxy.split(':')
                port = int(port)

                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.settimeout(timeout)
                result = sock.connect_ex((host, port))
                sock.close()

                if result == 0:
                    logger.info(f"✓ Прокси {proxy} отвечает (базовая проверка)")
                    return True
                else:
                    return False
            except:
                return False

        except Exception as e:
            logger.warning(f"✗ Прокси {proxy} ошибка: {e}")
            return False

    def get_working_proxy(self):
        """Найти рабочий прокси"""
        logger.info("🔍 Поиск рабочего прокси...")

        # Если список пуст, загружаем
        if not self.proxy_list:
            if not self.fetch_proxies():
                return None

        # Проверяем прокси по очереди
        attempts = 0
        max_attempts = min(30, len(self.proxy_list))

        while attempts < max_attempts:
            if self.current_index >= len(self.proxy_list):
                self.current_index = 0
                # Перезагружаем список
                if not self.fetch_proxies():
                    break

            proxy = self.proxy_list[self.current_index]
            self.current_index += 1
            attempts += 1

            if proxy in self.failed_proxies:
                continue

            if self.test_proxy(proxy, timeout=3):
                self.current_proxy = proxy
                self.stats['working_proxies'] += 1
                logger.info(f"🎯 Активный прокси: {proxy}")
                return proxy
            else:
                self.failed_proxies.add(proxy)
                self.stats['failed_proxies'] += 1

        logger.error("❌ Не найдено рабочих прокси")
        return None

    def get_current_proxy(self):
        """Получить текущий прокси"""
        if not self.current_proxy:
            return self.get_working_proxy()
        return self.current_proxy

    def mark_failed_and_rotate(self):
        """Отметить прокси как нерабочий и переключиться"""
        if self.current_proxy:
            logger.warning(f"⚠️ Прокси {self.current_proxy} упал")
            self.failed_proxies.add(self.current_proxy)
            self.current_proxy = None
        return self.get_working_proxy()

    def get_stats(self):
        """Получить статистику"""
        return {
            **self.stats,
            'current_proxy': self.current_proxy,
            'last_update': self.last_update.isoformat() if self.last_update else None,
            'available_proxies': len(self.proxy_list) - len(self.failed_proxies)
        }


# Глобальный менеджер прокси
proxy_manager = ProxyManager()


# ============= API ENDPOINTS =============

@app.route('/')
def index():
    """Главная страница"""
    return jsonify({
        'status': 'ok',
        'service': 'Telegram Proxy Bot API',
        'version': '1.0.0',
        'endpoints': {
            '/api/proxy': 'Получить текущий прокси',
            '/api/telegram-link': 'Получить ссылку для Telegram',
            '/api/stats': 'Статистика',
            '/api/rotate': 'Принудительная ротация'
        }
    })


@app.route('/api/proxy', methods=['GET'])
def get_proxy():
    """Получить текущий рабочий прокси"""
    try:
        proxy = proxy_manager.get_current_proxy()

        if not proxy:
            return jsonify({
                'success': False,
                'error': 'Нет доступных прокси'
            }), 503

        host, port = proxy.split(':')

        return jsonify({
            'success': True,
            'proxy': {
                'host': host,
                'port': int(port),
                'full': proxy,
                'type': 'socks5'
            }
        })

    except Exception as e:
        logger.error(f"Ошибка API /api/proxy: {e}")
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@app.route('/api/telegram-link', methods=['GET'])
def get_telegram_link():
    """Получить ссылку для автоматического применения в Telegram"""
    try:
        proxy = proxy_manager.get_current_proxy()

        if not proxy:
            return jsonify({
                'success': False,
                'error': 'Нет доступных прокси'
            }), 503

        host, port = proxy.split(':')

        # Создаем ссылку для Telegram
        # Формат: tg://socks?server=HOST&port=PORT
        telegram_link = f"tg://socks?server={host}&port={port}"

        return jsonify({
            'success': True,
            'link': telegram_link,
            'proxy': {
                'host': host,
                'port': int(port),
                'type': 'socks5'
            },
            'instructions': 'Нажмите на ссылку чтобы автоматически применить прокси в Telegram'
        })

    except Exception as e:
        logger.error(f"Ошибка API /api/telegram-link: {e}")
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@app.route('/api/stats', methods=['GET'])
def get_stats():
    """Получить статистику работы"""
    try:
        stats = proxy_manager.get_stats()
        return jsonify({
            'success': True,
            'stats': stats
        })
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@app.route('/api/rotate', methods=['POST'])
def rotate_proxy():
    """Принудительно переключить прокси"""
    try:
        new_proxy = proxy_manager.mark_failed_and_rotate()

        if not new_proxy:
            return jsonify({
                'success': False,
                'error': 'Не удалось найти новый прокси'
            }), 503

        host, port = new_proxy.split(':')

        return jsonify({
            'success': True,
            'message': 'Прокси успешно переключен',
            'proxy': {
                'host': host,
                'port': int(port),
                'full': new_proxy
            }
        })

    except Exception as e:
        logger.error(f"Ошибка API /api/rotate: {e}")
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@app.route('/api/health', methods=['GET'])
def health_check():
    """Проверка здоровья сервиса"""
    return jsonify({
        'status': 'healthy',
        'timestamp': datetime.now().isoformat()
    })


# ============= ФОНОВЫЕ ЗАДАЧИ =============

def auto_update_proxies():
    """Автоматически обновлять список прокси"""
    while True:
        time.sleep(1800)  # Каждые 30 минут
        logger.info("🔄 Автоматическое обновление списка прокси...")
        proxy_manager.fetch_proxies()


def auto_check_current_proxy():
    """Автоматически проверять текущий прокси"""
    while True:
        time.sleep(300)  # Каждые 5 минут
        if proxy_manager.current_proxy:
            logger.info("🔍 Проверка текущего прокси...")
            if not proxy_manager.test_proxy(proxy_manager.current_proxy):
                logger.warning("⚠️ Текущий прокси не работает, переключаемся...")
                proxy_manager.mark_failed_and_rotate()


# ============= ЗАПУСК =============

if __name__ == '__main__':
    print("""
    ╔═══════════════════════════════════════════╗
    ║   Telegram Proxy Bot - Backend API       ║
    ║   Автоматическая ротация прокси          ║
    ╚═══════════════════════════════════════════╝
    """)

    # Загружаем начальный список прокси
    logger.info("🚀 Инициализация...")
    proxy_manager.fetch_proxies()
    proxy_manager.get_working_proxy()

    # Запускаем фоновые задачи
    update_thread = threading.Thread(target=auto_update_proxies, daemon=True)
    update_thread.start()

    check_thread = threading.Thread(target=auto_check_current_proxy, daemon=True)
    check_thread.start()

    # Запускаем Flask сервер
    logger.info("✓ Backend API запущен!")
    app.run(host='0.0.0.0', port=5000, debug=False)