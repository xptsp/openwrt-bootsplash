include $(TOPDIR)/rules.mk

PKG_NAME:=bootsplash
PKG_VERSION:=3.0
PKG_RELEASE:=1

include $(INCLUDE_DIR)/package.mk

define Package/bootsplash
  SECTION:=utils
  CATEGORY:=Utilities
  TITLE:=Python framebuffer boot splash screen
  DEPENDS:=+python3-pillow
  PKGARCH:=all
endef

define Package/bootsplash/description
  A lightweight Python 3 boot splash utility for OpenWrt (+python3-pillow) that
  renders a text-free PNG/JPEG/WebP framebuffer image with a configurable
  progress bar, instant single-keypress dismissal behind a USB KVM switch, and
  a lock-free handoff to Xorg/XFCE.
endef

define Package/bootsplash/conffiles
/etc/config/bootsplash
/etc/splash.png
/etc/splash.jpg
/etc/splash.webp
endef

define Build/Compile
endef

define Package/bootsplash/install
	$(INSTALL_DIR) $(1)/usr/bin
	$(INSTALL_BIN) ./files/bootsplash.py $(1)/usr/bin/bootsplash.py

	$(INSTALL_DIR) $(1)/etc/init.d
	$(INSTALL_BIN) ./files/bootsplash.init $(1)/etc/init.d/bootsplash

	$(INSTALL_DIR) $(1)/etc/config
	$(INSTALL_CONF) ./files/bootsplash.config $(1)/etc/config/bootsplash

	$(INSTALL_DIR) $(1)/etc
	$(INSTALL_DATA) ./files/splash.webp $(1)/etc/splash.webp
endef

define Package/bootsplash/postinst
#!/bin/sh
[ -n "$${IPKG_INSTROOT}" ] || {
	/etc/init.d/bootsplash enable
}
exit 0
endef

$(eval $(call BuildPackage,bootsplash))
