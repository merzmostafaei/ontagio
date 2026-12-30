"""Texts of the e-mails. Ontagio speaks English only: LANG. The Spanish texts are kept, and nothing uses them."""

LANG = "en"

FOOT = {"es": "\n\nOntagio. Nadie de Ontagio te pedirá nunca un código ni tu contraseña.\n",
        "en": "\n\nOntagio. Nobody from Ontagio will ever ask you for a code or your password.\n"}
MAIL = {
    "approve": {
        "es": ("¿Eres tú? Inicio de sesión en Ontagio",
               "¿Eres tú?\n\nAlguien ha escrito tu contraseña para entrar en Ontagio.\n\nNavegador: {browser}\nDispositivo: {device}\n"
               "Hora: {time}\n\nResponde aquí, Sí o No:\n{link}\n\nPara decir Sí tendrás que escribir el número que ves en la página de inicio de sesión. "
               "Si no tienes esa página delante, no eres tú: responde No.\nEl enlace vale 10 minutos y una sola vez."),
        "en": ("Is this you? Ontagio sign-in",
               "Is this you?\n\nSomebody typed your password to sign in to Ontagio.\n\nBrowser: {browser}\nDevice: {device}\n"
               "Time: {time}\n\nAnswer here, Yes or No:\n{link}\n\nTo say Yes you type the number shown on the sign-in page. "
               "If you do not have that page in front of you, it is not you: answer No.\nThe link works for 10 minutes and only once.")},
    "code": {
        "es": ("Tu código de Ontagio", "Tu código para entrar en Ontagio:\n\n{code}\n\nNavegador: {browser}\nDispositivo: {device}\nHora: {time}\n\n"
               "Vale 10 minutos y una sola vez. Escríbelo solo en la página donde has puesto tu contraseña. Si no lo has pedido tú, cambia tu contraseña."),
        "en": ("Your Ontagio code", "Your code to sign in to Ontagio:\n\n{code}\n\nBrowser: {browser}\nDevice: {device}\nTime: {time}\n\n"
               "It works for 10 minutes and only once. Type it only on the page where you entered your password. If you did not ask for it, change your password.")},
    "reset": {
        "es": ("Cambiar tu contraseña de Ontagio", "Alguien ha pedido una contraseña nueva para tu cuenta.\n\nCámbiala aquí:\n{link}\n\n"
               "Vale 10 minutos y una sola vez. Después entrarás como siempre, con el segundo paso. Si no lo has pedido tú, no hagas nada."),
        "en": ("Change your Ontagio password", "Somebody asked for a new password for your account.\n\nChange it here:\n{link}\n\n"
               "It works for 10 minutes and only once. Afterwards you sign in as always, with the second step. If you did not ask for it, do nothing.")},
    "invite": {
        "es": ("Te han dado acceso a Ontagio", "Una persona de tu empresa te ha dado acceso a Ontagio.\n\nElige tu contraseña aquí:\n{link}\n\n"
               "Vale 24 horas y una sola vez. Si ha caducado, pulsa «He olvidado mi contraseña» en la página de inicio. Si no esperabas este mensaje, no hagas nada."),
        "en": ("You have been given access to Ontagio", "Somebody in your company gave you access to Ontagio.\n\nChoose your password here:\n{link}\n\n"
               "It works for 24 hours and only once. If it has expired, press “I forgot my password” on the sign-in page. If you did not expect this message, do nothing.")},
    "new_email": {
        "es": ("Confirma tu nuevo email en Ontagio", "Confirma que quieres usar esta dirección para entrar en Ontagio:\n{link}\n\nVale 10 minutos y una sola vez."),
        "en": ("Confirm your new Ontagio e-mail", "Confirm that you want to use this address to sign in to Ontagio:\n{link}\n\nIt works for 10 minutes and only once.")},
    "password_changed": {
        "es": ("Tu contraseña de Ontagio ha cambiado", "La contraseña de tu cuenta cambió el {time}. Hemos olvidado todos tus dispositivos.\n\nSi no has sido tú, avisa ahora a tu administrador."),
        "en": ("Your Ontagio password has changed", "The password of your account changed on {time}. We forgot all your devices.\n\nIf it was not you, tell your administrator now.")},
    "email_changed": {
        "es": ("Tu email de Ontagio ha cambiado", "Tu cuenta de Ontagio usa otra dirección desde el {time}. Esta ya no sirve para entrar.\n\nSi no has sido tú, avisa ahora a tu administrador."),
        "en": ("Your Ontagio e-mail has changed", "Your Ontagio account uses another address since {time}. This one no longer signs in.\n\nIf it was not you, tell your administrator now.")},
}


def mail(kind, **values):
    subject, text = MAIL[kind][LANG]
    return subject, text.format(**values) + FOOT[LANG]
