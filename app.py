from config import API_TOKEN


def main():
    print('Configuration loaded' if API_TOKEN else 'Token not configured')


if __name__ == '__main__':
    main()
